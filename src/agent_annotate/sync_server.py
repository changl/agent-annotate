#!/usr/bin/env python3
"""
annotate sync_server.py — stdlib-only HTTP server for annotatable HTML artifacts.

Directory-layout pages, version history and comment lifecycle.

USAGE (directory layout, version-pivot, comment lifecycle)
────────────────────────────────────────────────────────────────────────────

    python sync_server.py --slug-dir <slug-dir>/ [--port N] [--public-base-path /slug] \\
        [--bus-dir ~/.claude/annotate-bus/<project>]

    Expected layout under <slug-dir>:
        current.html         (symlink → versions/vN.html)
        current.meta.json    { current: "vN", history: [{version, ts, label}] }
        comments.json        v2 shape (see below)
        versions/vN.html     frozen per-version HTML
        archive/             archived comments snapshots

    v2 comment store shape:
        {
          "schema_version": 2,
          "anchors": {
            "<anchor_id>": [
              { "id": str, "anchor_id": str, "text": str, "author": str,
                "created_at": iso, "version": "vN",
    "status": "open" | "addressed_by_agent" | "resolved_in_version" |
              "user_confirmed" | "archived",
                "response_text": str | null,
                "replies": [ { "author": str, "text": str, "ts": iso } ],
                "decision_request": { "prompt": str, "options": [str, ...] } | null,
                "decision": { "verdict": "accept"|"reject"|"changes"|"comment",
                              # "changes" = Request changes (text required);
                              # "comment" = free-text answer (text required)
                              "text": str | null, "ts": iso, "by": str } | null,
                "decision_history": [ { "verdict": ..., "text": ..., "ts": ..., "by": ... }, ... ]
                                     # prior decisions, oldest first; a comment
                                     # gains an entry here each time a NEW
                                     # decision overwrites an existing one
              },
              ...
            ]
          },
          "archived": { "<anchor_id>": [ ... ] }
        }

    Routes:
      GET  /                                → current.html (?v=vN → versions/vN.html)
      GET  /current.meta.json               → current meta JSON (?view=page: of the older versions only their names)
      GET  /comments.json                   → entire v2 comment store
      GET  /api/comments?status=&version=   → filtered comments
      PUT  /api/comments/<id>               → set status / response_text / decision_request
      POST /api/comments/<id>/reply         → append a thread reply
      POST /api/comments/<id>/archive       → move comment to archived
      POST /api/comments/<id>/answer-later  → {"on": bool}: set an unanswered question
                                              aside (page state; no bus event)
      POST /api/comments/<id>/decision      → answer a posed decision_request
                                              (accept/reject/changes/comment/select);
                                              pushes to session.
                                              Re-posting on an already-decided
                                              comment REVISES it: the prior
                                              decision moves to decision_history,
                                              and the reply + both bus events
                                              carry the reversal explicitly.
      POST /api/comments                    → v2 whole-store POST OR
                                              v2-compatible single-comment create
                                              (may carry decision_request; v2.19)
      GET  /api/capabilities                → {"version","batch","rounds","decision_schema",
                                               "verdicts"}
      GET  /api/board                       → {"board","ready","counts","checked_at"}: the
                                              project's board link and its cached
                                              ready count (board.py; never waits on bd)
      POST /api/comments/batch             → {"items":[...], "idempotency":"anchor"|null}
                                              creates/updates many decision cards at once
      POST /api/rounds/submit               → close a review round: clears
                                              decision.round_pending on every deferred
                                              verdict and emits ONE session_push{round:true}
      POST /api/rounds/discard              → clear round_pending flags without pushing
      *                                     → serve public assets/attachments from <slug-dir>

    Optional request header X-Annotate-Session: <id> — when present, every bus
    event the request emits carries session_id (agents/CLIs send it, browsers
    never do).

    NDJSON bus: every comment event appends to <bus-dir>/<slug>.ndjson.
    Author extraction reads Cf-Access-Authenticated-User-Email header.

"""

if __name__ == "__main__":  # 3ifq: ahead of the imports below, so the re-exec repeats as little as it can
    from agent_annotate.server_malloc import use_server_allocator
    use_server_allocator()

import argparse
import difflib
import faulthandler
import functools
import gzip
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import tomllib
import types
import urllib.error
import urllib.parse
import uuid
from concurrent.futures import Future
from contextlib import contextmanager, nullcontext, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .extract import ExtractionError, build_content_document, has_canvas_sentinels
from .hooks.decision_state import is_live_card as _is_live_card
from .hooks.decision_state import is_set_aside as _is_set_aside
from .page_names import page_name
from .paths import BUS_ROOT, MONITOR_OFFSET_ROOT, MONITOR_ROOT, PROJECTS_TOML, STATE_DIR, WEB_DIR
from .submitted import _rows, answer_of, comment_view, commit, copy_view, human, remember, store_view
from .updates import runtime_manifest

RUNTIME_MANIFEST = runtime_manifest()
# (project, slug) of this v2 server, set in main(); /api/capabilities reports
# it against the installed release (version_guard.cached_server_status).
VERSION_GUARD_PAGE: tuple[str, str] | None = None

SKILL_STATE_DIR = STATE_DIR  # compatibility name retained for the v2.11 server code


# ────────────────────────────────────────────────────────────────────────────
# Free port discovery
# ────────────────────────────────────────────────────────────────────────────
def _reserved_ports(slug_dir: Path | None = None) -> dict[int, str]:
    from .cli import _registry_entries
    return {int(record["port"]): str(record.get("slug_dir") or "unknown page")
            for _, _, record in _registry_entries() if record.get("port")
            and not (slug_dir is not None and record.get("slug_dir")
                     and Path(record["slug_dir"]).resolve() == slug_dir.resolve())}


def find_free_port(start: int, slug_dir: Path | None = None) -> int:
    """Try ports starting at `start`, return the first free one."""
    port = start
    reserved = _reserved_ports(slug_dir)
    while port < start + 20:
        if port in reserved:
            port += 1
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            # Match HTTPServer.allow_reuse_address so a coordinated same-port
            # restart is not mistaken for a collision while old connections
            # remain in TIME_WAIT. An active listener still makes bind fail.
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("localhost", port))
                return port
            except OSError:
                port += 1
    raise RuntimeError(f"No free port found starting at {start}")


# ────────────────────────────────────────────────────────────────────────────
# Mime
# ────────────────────────────────────────────────────────────────────────────
def _mime(suffix: str) -> str:
    return {
        ".html": "text/html; charset=utf-8",
        ".htm":  "text/html; charset=utf-8",
        ".css":  "text/css",
        ".js":   "application/javascript",
        ".json": "application/json",
        ".svg":  "image/svg+xml",
        ".png":  "image/png",
        ".jpg":  "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif":  "image/gif",
        ".webp": "image/webp",
        ".avif": "image/avif",
        ".webm": "video/webm",
        ".mp4":  "video/mp4",
        ".pdf":  "application/pdf",
        ".ico":  "image/x-icon",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
        ".ttf":  "font/ttf",
    }.get(suffix.lower(), "application/octet-stream")


# Files under assets/ and attachments/ that may open inline (inert types).
_INLINE_UPLOADS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf"})
# Opaque frames may display these inert page-owned images and videos.
_INLINE_PAGE_ASSETS = (_INLINE_UPLOADS - {".pdf"}) | {".avif", ".ico", ".webm", ".mp4"}


_IMMUTABLE = "public, max-age=31536000, immutable"
_NO_STORE = "no-store, max-age=0, must-revalidate"

# /assets/<digits>/<known asset name> — the stamp must match the served bytes.
_WEB_ASSETS = frozenset({"shell.js", "shell.css", "content.css", "daisyui.css", "adapter.js", "diagram-plot.js",
                         "quill.js", "quill.snow.css",
                         "RobotoVariable.woff2", "RobotoVariable-Italic.woff2",
                         "app.js", "app.css", "library.js", "findings.js", "typed.js"})
_ASSET_PATH_RE = re.compile(r"^/assets/(\d+)/(" + "|".join(re.escape(name) for name in sorted(_WEB_ASSETS)) + r")$")
_COMPRESSIBLE = frozenset({"text/javascript", "application/javascript", "text/css", "text/html",
                           "application/json", "image/svg+xml"})


def _accepts_gzip(value: str) -> bool:
    qualities = {}
    for item in value.lower().split(","):
        encoding, *params = item.strip().split(";")
        encoding = encoding.strip()
        quality = 1.0
        for param in params:
            key, _, number = param.strip().partition("=")
            if key == "q":
                try:
                    quality = float(number)
                except ValueError:
                    quality = 0
        qualities[encoding] = quality
    return 0 < qualities.get("gzip", qualities.get("*", 0)) <= 1


def _mtime_stamp(path) -> str:
    """Content-derived numeric asset key, stable across installs and copies.
    Falls back to a CONSTANT
    ('0') when the file can't be statted: a clock-based fallback minted a new
    stamp every second, so any document referencing a missing asset came back
    byte-different on every request and HTTP caching was defeated entirely."""
    if path is not None:
        try:
            return _asset_stamp(_asset_bytes(Path(path)))
        except OSError:
            pass
    return "0"


@functools.lru_cache(maxsize=32)
def _asset_stamp(data: bytes) -> str:
    return str(int(hashlib.sha256(data).hexdigest()[:16], 16))


@functools.lru_cache(maxsize=32)
def _asset_gzip(data: bytes) -> tuple[bytes, bool]:
    """uzd: an asset's served representation, compressed once per content (a cold FLD open gzipped ~240 ms of them)."""
    packed = gzip.compress(data, compresslevel=6, mtime=0)
    return (packed, True) if len(packed) < len(data) else (data, False)


_FONTS = ("RobotoVariable.woff2", "RobotoVariable-Italic.woff2")


def _file_key(path: Path):
    try:
        s = path.stat()
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    except OSError:
        return None


_STAMPS = threading.local()


@contextmanager
def _stamps_once():
    """Within one /api/poll, each file is stamped once for every read it answers for."""
    _STAMPS.memo = {}
    try:
        yield
    finally:
        _STAMPS.memo = None


def _once(key, take):
    """take(), or inside _stamps_once() the first answer it gave for `key`."""
    memo = getattr(_STAMPS, "memo", None)
    if memo is None:
        return take()
    if key not in memo:
        memo[key] = take()
    return memo[key]


_PROJECTS_CONFIG: list = [None, {}]
_PROJECTS_LOCK = threading.Lock()


def _projects_config() -> dict:
    """projects.toml parsed, re-read only when the file changes: a Send asked once per item (0xod). Read-only."""
    with _PROJECTS_LOCK:  # an older read never replaces a newer one, and the answer is the entry that matched
        key = (PROJECTS_TOML, _file_key(PROJECTS_TOML))
        if key != _PROJECTS_CONFIG[0]:
            config = tomllib.loads(PROJECTS_TOML.read_text()) if key[1] else {}
            _PROJECTS_CONFIG[:] = [key, config]
        return _PROJECTS_CONFIG[1]


_GZIPPED = {}  # sha256 of a body -> its gzip: an unchanged poll answer is not compressed again


def _gzip(body: bytes) -> bytes:
    if len(body) > 1 << 20:
        return gzip.compress(body, compresslevel=6, mtime=0)
    key = hashlib.sha256(body).digest()
    if (packed := _GZIPPED.get(key)) is None:
        packed = gzip.compress(body, compresslevel=6, mtime=0)
        if len(_GZIPPED) >= 64:
            _GZIPPED.clear()
        _GZIPPED[key] = packed
    return packed


def _metadata_stamp(path: Path):
    return _once(("file", str(path)), lambda: _take_metadata_stamp(path))


def _take_metadata_stamp(path: Path):
    from .categories import MAX_PLAN_BYTES

    # A mapped JSON edit can leave the inode and timestamps unchanged.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if stat.S_ISREG(info.st_mode):
                with os.fdopen(fd, "rb", closefd=False) as source:
                    digest = hashlib.sha256(source.read(MAX_PLAN_BYTES + 1)).digest()
                # Past the hashed prefix (read-state.json has no cap), a save still changes the stat.
                return digest if info.st_size <= MAX_PLAN_BYTES else (
                    digest, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        finally:
            os.close(fd)
    except FileNotFoundError:
        return None
    except OSError:
        pass
    return _file_key(path)


def _asset_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix == ".css":
        # CSS and its fonts need independent immutable keys. Include the font
        # hashes in the served CSS bytes so changing a font also changes its key.
        for name in _FONTS:
            ref = f"url({name})".encode()
            if ref in data:
                data = data.replace(ref, f"url(../{_mtime_stamp(path.with_name(name))}/{name})".encode())
    return data


# ────────────────────────────────────────────────────────────────────────────
# V2 storage helpers (file lock + shape coercion)
# ────────────────────────────────────────────────────────────────────────────
from .store import (  # noqa: E402,F401  (tests inspect the held locks)
    _STORE_LOCAL,
    _STORE_LOCK,
    Unreadable,  # noqa: E402  (cold.Unreadable is one)
)
from .store import bus_append as _bus_append  # noqa: E402
from .store import transaction as _locked_store  # noqa: E402
from .store import write_json as _atomic_write_json  # noqa: E402

# New for every server process, so a restart on a recycled pid and port is still a new server.
_INSTANCE = secrets.token_hex(8)


class ReviewHTTPServer(http.server.ThreadingHTTPServer):
    # Browsers fetch the locally bundled editor and theme assets concurrently.
    request_queue_size = 64


_HEAD_OPEN = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)
_DOCUMENT_START = re.compile(r"\A(?:\ufeff)?\s*(?:<!doctype[^>]*>\s*)?(?:<html(?:\s[^>]*)?>)?", re.IGNORECASE)


def _insert_in_head(html: str, tag: str) -> str:
    """Put a tag at the start of <head> (attributes allowed), or after the
    doctype and <html> when there is no head: never before the doctype,
    which would render the document in quirks mode."""
    match = _HEAD_OPEN.search(html) or _DOCUMENT_START.match(html)
    return html[:match.end()] + tag + html[match.end():]


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


_RECEIPTS: dict = {}


def _receipts(path) -> list:
    """rounds.ndjson parsed, reused while the file is unchanged (read-only: callers must not mutate)."""
    from .review_history import _events
    try:
        st = Path(path).stat()
        stat = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    except FileNotFoundError:
        stat = None
    hit = _RECEIPTS.get(str(path))
    if stat is None or not hit or hit[0] != stat:
        hit = _RECEIPTS[str(path)] = (stat, list(_events(path)))
    return hit[1]


def _iso_timestamp(value: Any) -> float:
    if not isinstance(value, str) or not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


# Replies the decision route writes itself; the reviewer's own notes are the rest.
_GENERATED_REPLY = re.compile(r"^(💬 Answer in words: |☑ Selected: |↻ Changes requested: |✓ Accepted|✗ Rejected|↺ Changed to )")


def _reviewer_notes(comment: dict) -> list[dict]:
    return [r for r in (comment.get("replies") if isinstance(comment.get("replies"), list) else [])
            if isinstance(r, dict) and not str(r.get("author", "")).startswith("agent:")
            and not _GENERATED_REPLY.match(str(r.get("text", "")))]


def _note_unsent(comment: dict, reply: dict) -> bool:
    # New notes carry sent_at (None until a Send delivers them); older ones
    # fall back to the card's last send time.
    if reply.get("discarded_at"):
        return False
    if "sent_at" in reply:
        return not reply["sent_at"]
    flagged = _iso_timestamp(comment.get("flagged_at")) if comment.get("flagged_at") else 0.0
    return max(_iso_timestamp(reply.get("ts")), _iso_timestamp(reply.get("edited_at"))) > flagged


def _unsent_notes(comment: dict, authors: set[str] | None = None) -> list[str]:
    """The reviewer's notes added or edited since this card was last sent, in
    order. Every one goes out: a second note never hides the first (Chang,
    2026-10-30)."""
    notes = _reviewer_notes(comment)
    decision = comment.get("decision") if isinstance(comment.get("decision"), dict) else {}
    answer = next((r for r in notes if decision.get("via") == "reply" and decision.get("round_pending")
                   and r.get("author") == decision.get("by") and r.get("ts") == decision.get("ts")
                   and r.get("text") == decision.get("text")), None)
    return [str(r.get("text", "")) + (" (edited)" if r.get("edited_at") else "")
            for r in notes if r is not answer and _note_unsent(comment, r) and (authors is None or r.get("author") in authors)]


def _answer_message(comment: dict, decision: dict) -> dict | None:
    """The unsent reply that only repeats this answer: the decision route wrote it, or it is the reply that gave the answer."""
    def repeats(r):
        text, said = str(r.get("text", "")), str(decision.get("text") or "")
        if decision.get("via") == "reply":
            return not _GENERATED_REPLY.match(text) and (text == said or bool(r.get("edited_at")))
        verdict, plain = decision.get("verdict"), {"accept": "✓ Accepted", "reject": "✗ Rejected"}
        written = (plain[verdict] + ("\n\n" + said if said else "") if verdict in plain
                   else {"changes": "↻ Changes requested: ", "select": "☑ Selected: "}.get(verdict, "💬 Answer in words: ") + said)
        changed = (written + "\n\n(revised verdict; was ", "↺ Changed to " + written + " (was ")
        return text == written or text.startswith(changed) and text.endswith(")")
    return next((r for r in comment.get("replies") or [] if isinstance(r, dict) and "sent_at" in r and _note_unsent(comment, r)
                 and (r.get("author"), r.get("ts")) == (decision.get("by"), decision.get("ts")) and repeats(r)), None)


def _answering_reply(comment: dict) -> dict | None:
    """The reply that gave this card's unsent answer (5wxh: the two are one text)."""
    d = comment.get("decision")
    if not (isinstance(d, dict) and d.get("via") == "reply" and d.get("round_pending")):
        return None
    same = [r for r in comment.get("replies") or [] if isinstance(r, dict) and (r.get("author"), r.get("ts")) == (d.get("by"), d.get("ts"))]
    return next((r for r in same if r.get("text") == d.get("text")), same[0] if same else None)


def _join_reply_answers(store: dict) -> None:
    """Cards an earlier release left apart: the answer says what its reply says now. With the reply gone the words stay
    to be read, and nothing goes out."""
    for items in (store.get("anchors") or {}).values():
        for c in items:
            d = c.get("decision")
            if not (isinstance(d, dict) and d.get("via") == "reply" and d.get("round_pending")):
                continue
            if reply := _answering_reply(c):
                d["text"] = reply.get("text")
            else:
                d.pop("round_pending")
                d.update(discarded=True, discarded_at=_now_iso())


def _take_answer_back(comment: dict) -> None:
    """Its reply was deleted: the reviewer's next unsent note answers the question now, else what answered it before, if anything."""
    d, history = comment["decision"], comment.get("decision_history") or []
    if note := next((r for r in _reviewer_notes(comment) if r.get("author") == d.get("by") and _note_unsent(comment, r)), None):
        d.update(id=uuid.uuid4().hex, text=note.get("text"), ts=note.get("ts"))
        return
    if sent := _sent_before(history):
        history.remove(sent)
        comment["decision"] = sent
    else:
        comment.pop("decision")
    if comment.get("status") == "open":
        comment["status"] = (comment_view(comment) or {}).get("status") or "open"


def _sent_before(history: list) -> dict | None:
    return next((h for h in reversed(history) if isinstance(h, dict) and h.get("verdict")
                 and not h.get("round_pending") and not h.get("discarded")), None)


def _discarded_before(comment: dict, authors: set[str]) -> bool:
    """He discarded this answer before `discarded_at` was written, and it still goes out: pressing Discard again takes it."""
    d = comment.get("decision")
    return bool(isinstance(d, dict) and d.get("discarded") and not d.get("discarded_at") and d.get("by") in authors
                and comment.get("status") != "archived" and _answer_message(comment, d))


def _discard_answer(comment: dict, authors: set[str], now: str) -> None:
    """The unsent answer of `authors` on this card, and those it replaced before any Send, do not go out. They stay
    on the card, marked; an answer that was sent before is the card's answer again. No note of theirs changes,
    and no reply leaves the list: an open note editor saves by its place in it."""
    decision, history = comment["decision"], comment.get("decision_history") or []
    dropped = [d for d in [*history, decision] if isinstance(d, dict) and d.get("by") in authors
               and (d.get("round_pending") or d is decision)]
    for d in dropped:
        # A reply that gave an answer replaced since then goes as a note: it stays one.
        message = None if d is not decision and d.get("via") == "reply" else _answer_message(comment, d)
        d.pop("round_pending", None)
        d.update(discarded=True, discarded_at=now)
        if message:
            message["discarded_at"] = now
    sent = _sent_before(history)
    if sent is None:
        return
    # UI-14: the card shows what the agent has.
    history.remove(sent)
    history.append(decision)
    comment["decision"] = sent


def _own_edited(comment: dict, authors: set[str] | None = None) -> bool:
    """The reviewer changed the words of their own comment since it last went out: the edit noted that delivery's time.
    A missing sent mark alone proves nothing: up to 2.43.6 a Save without a change took it off too. Nor does a note of
    an earlier delivery: 2.43.6, put back for a while, sends the words and leaves the note."""
    return bool(comment.get("flagged_at") and comment.get("edited_since") == comment["flagged_at"]
                and not comment.get("flagged_for_session") and human(comment.get("author"))
                and not comment.get("decision_request") and (authors is None or comment.get("author") in authors))


def _own_words(comment: dict, authors: set[str] | None = None) -> str:
    """What goes out of the reviewer's own comment, beside its replies: all of it the first time, then only when edited."""
    if comment.get("decision_request") or not human(comment.get("author")) or (authors is not None and comment.get("author") not in authors):
        return ""
    if comment.get("flagged_for_session"):
        return ""
    if _own_edited(comment):
        return "Edited comment: " + str(comment.get("text") or "")
    return "" if comment.get("flagged_at") else str(comment.get("text") or "")


def _mark_notes_sent(comment: dict, now: str, authors: set[str] | None = None) -> None:
    # Only notes that track it; older replies keep going by the card's send time.
    for r in _rows(comment.get("replies")):
        if (isinstance(r, dict) and human(r.get("author")) and "sent_at" in r and not r["sent_at"] and not r.get("discarded_at")
                and (authors is None or r.get("author") in authors)):
            r["sent_at"] = now


def _held_ids(payload: dict) -> set | None:
    """em5q: cards a Send leaves out because their newest save was not confirmed (None: invalid)."""
    held = payload.get("held") or []
    if not isinstance(held, list) or len(held) > 1000 or not all(isinstance(i, str) and len(i) <= 200 for i in held):
        return None
    return set(held)


def _written_after(payload: dict):
    """(name, time) -> was it written after the press of this Send, here or on another screen? Then it waits for the next one,
    whatever kind it is. `since`: the press, in this server's time; `what`: the names of what was there then, or came from the
    saves this Send waited for (shell.js: partNames), by card. A page without them: nothing is. A time of whole seconds (the
    cards') cannot say which came first within one, so there only the name counts; a Library revision's is exact."""
    what, since = payload.get("what"), _iso_timestamp(payload.get("since"))
    if not isinstance(what, dict) or not since:
        return lambda name, ts: False
    names = {name for some in what.values() if isinstance(some, list) for name in some if isinstance(name, str)}
    return lambda name, ts: _iso_timestamp(ts) >= (since if "." in str(ts) else int(since)) and name not in names


def _after_press(payload: dict, store: dict, authors: set[str]) -> set[str]:
    """The cards with such a part. A part's name counts on any card: a new version takes parts along to its own copy."""
    late = _written_after(payload)
    def mine(who):
        return isinstance(who, str) and who in authors
    def parts(c):
        def name(*bits):
            return "|".join(str(b or "") for b in bits)
        d = c.get("decision") if isinstance(c.get("decision"), dict) else {}
        reopen = (_rows(c.get("reopened")) or [{}])[-1]
        edited = c.get("edited_at") if mine(c.get("edited_by") or c.get("author")) else None  # also a card of the agent he opened again
        if edited or mine(c.get("author")):
            yield name("comment", c["id"], edited), edited or c.get("created_at")
        if mine(c.get("restored_by")):
            yield name("restored", c["id"], c.get("restored_at")), c.get("restored_at")
        if d.get("round_pending") and mine(d.get("by")):
            yield name("answer", d.get("id"), d["by"], d.get("ts"), d.get("verdict")), d.get("ts")
        if c.get("round_pending") and mine(reopen.get("by")):
            yield name("reopen", c["id"], reopen.get("ts")), reopen.get("ts")
        for r in _rows(c.get("replies")):
            if mine(r.get("author")) and _note_unsent(c, r):
                yield name(r["author"], r.get("ts"), r.get("edited_at"), r.get("text")), r.get("edited_at") or r.get("ts")
    return {c["id"] for items in store["anchors"].values() for c in items
            if isinstance(c.get("id"), str) and any(late(name, ts) for name, ts in parts(c))}


def _places(store: dict, ids: set) -> dict:
    """Card id -> (anchor, document, number), for those of `ids` this page has, archived ones too."""
    found = {c.get("id"): (aid, c.get("doc"), c.get("number")) for area in ("anchors", "archived")
             for aid, items in store.get(area, {}).items() for c in items if c.get("id") in ids}
    from . import cold
    for cid in ids - set(found):  # H3: gone to cold storage; read from its index, never promoted
        if where := cold.live_id(store, cid):
            c = store.index.lists[where[0]][where[1]][where[2]]
            found[cid] = (where[1], c.get("doc"), c.get("number"))
    return found


def _hold_copies(store: dict, held: set) -> set:
    """em5q: a held card is held in every copy (same number, anchor and document), under the store lock;
    the held card itself may since have been archived."""
    found = _places(store, held)
    keys = {key for key in found.values() if key[2] is not None}
    return held | {c.get("id") for aid, items in store.get("anchors", {}).items() for c in items
                   if (aid, c.get("doc"), c.get("number")) in keys}


_TYPED_ID, _TYPED_MARK = re.compile(r"[A-Za-z0-9-]{1,64}"), re.compile(r"[a-z0-9:]{1,40}")


def _typed(payload: dict, author: str) -> list[dict]:
    """The typed texts a save carries, each with the id the page gave it and a mark of its exact words. Stored with the
    text, they tell every tab that this very text is here. A malformed one is left out: the words are saved all the same."""
    raw = payload.get("typed")
    return [{"id": t["id"], "mark": t["mark"]} for t in (raw[:20] if isinstance(raw, list) and human(author) else [])
            if isinstance(t, dict) and isinstance(t.get("id"), str) and _TYPED_ID.fullmatch(t["id"])
            and isinstance(t.get("mark"), str) and _TYPED_MARK.fullmatch(t["mark"])]


def _texts(c: dict):
    """The card's own text, its answers and its notes."""
    yield from (x for x in [c, c.get("decision"), *_rows(c.get("decision_history")), *_rows(c.get("replies"))] if isinstance(x, dict))


def _ids_of(text: dict) -> list[dict]:
    """The typed texts and saves this stored text came with (_typed)."""
    return [t for t in _rows(text.get("typed")) if isinstance(t.get("id"), str) and isinstance(t.get("mark"), str)]


def _holds(text: dict, typed: list[dict], author: str) -> bool:
    """This text of `author` came with this very save (mark "save"), or with these very words: it is a second try."""
    have, words = _ids_of(text), [t for t in typed if t["mark"] != "save"]
    return ((text.get("by") or text.get("author")) == author
            and (any(t in have for t in typed if t["mark"] == "save") or bool(words) and all(t in have for t in words)))


def _answer_names(d) -> set[str]:
    """What a page can call the answer on a card: its id, the ids of the saves that gave it, "" for none. A discarded one
    is another state (shell.js: answerId)."""
    if not (isinstance(d, dict) and d.get("verdict")):
        return {""}
    name = str(d.get("id") or d.get("ts"))
    return {name + "!"} if d.get("discarded") or d.get("discarded_at") else {
        name, *(t["id"] for t in _ids_of(d) if t["mark"] == "save")}


def _overtaken(payload: dict, *now) -> bool:
    """The page got no answer to this save and asks `again`, and what stood there at the press (`over`) has been replaced
    since, by hand on another screen: the repeat is refused. A first try is the last press and goes, as ever."""
    over = payload.get("over")
    return payload.get("again") is True and isinstance(over, list) and any(not any(o in names for o in over if isinstance(o, str)) for names in now)


def _finished(c: dict) -> str:
    """Why a card no longer waits for the reviewer, "" while it does (shell.js: finished)."""
    status = c.get("status")
    return ("withdrawn" if c.get("withdrawn") else status if status in ("addressed_by_agent", "resolved_in_version", "archived")
            else "later" if _is_set_aside(c) else "")


def _finished_since(payload: dict, store: dict, card: dict, order: dict) -> str | None:
    """The same for the card itself: `stood` was its state at the press, and by now the agent closed it or it was set aside.
    A repeat never opens it again. A question that a new version asks again still waits: that repeat is taken."""
    now, stood = _finished(card), payload.get("stood")
    if payload.get("again") is not True or not isinstance(stood, str) or now in ("", stood):
        return None
    if now == "later":
        return "it was set aside for later somewhere else"
    if any(not _finished(c) for c in _unanswered_copies(store, card, order)):
        return None
    return "the agent withdrew this question meanwhile" if now == "withdrawn" and card.get("status") != "resolved_in_version" else "the agent finished this card meanwhile"


def _newer_answers(store: dict, card: dict, order: dict) -> list[set[str]]:
    """The answer on this card now, and on other copies of its question those that wait for a Send or came with a later version."""
    from .cold import anchor_items
    def tells(c):
        d = c.get("decision")
        return (c is not card and c.get("status") != "archived" and isinstance(d, dict) and bool(d.get("verdict")) and not d.get("inherited")
                and type(c.get("number")) is int and c["number"] == card.get("number") and c.get("doc") == card.get("doc")
                and (bool(d.get("round_pending")) or _published_after(c, card, order)) and _same_question(c, card))
    return [_answer_names(card.get("decision")), *(_answer_names(c["decision"]) for c in anchor_items(store, card.get("anchor_id"), tells))]


def _bury(where: dict, text: dict) -> None:
    """A deleted text's saves: one that is asked again does not bring it back."""
    if ids := [t["id"] for t in _ids_of(text) if t["mark"] == "save"]:
        gone = where.get("deleted_saves")
        where["deleted_saves"] = [*(gone if isinstance(gone, list) else []), *ids][-200:]


def _buried(where: dict, typed: list[dict]) -> bool:
    gone = where.get("deleted_saves")
    return isinstance(gone, list) and any(t["mark"] == "save" and t["id"] in gone for t in typed)


def _same_unsent_answer(c: dict, author: str, chosen: tuple, text: str | None, old_page: bool) -> bool:
    """The reviewer's own answer, not sent yet, given once more: the page got no reply to the save and asked again.
    `old_page`: one without ids then opened the card again with the words in the box, and Send took them as an answer
    in words or a note: the words of the answer that is here are no second one, and never replace its choice."""
    d = c.get("decision")
    if (not isinstance(d, dict) or not d.get("round_pending") or d.get("discarded_at") or d.get("by") != author
            or c.get("status") not in ("open", "user_confirmed")):
        return False
    said = str(d.get("text") or "")
    words = said.partition("\n\n")[2].strip() if d.get("verdict") == "select" else said
    return ((d.get("verdict"), d.get("option_id"), d.get("text")) == (*chosen, text)
            or old_page and chosen == ("comment", None) and bool(text) and words == text)


def _same_unsent_note(c: dict, author: str, text: str) -> dict | None:
    """em5q: the same words by the same author, still unsent, are that note again (a save whose
    answer was lost, posted by the next Send): nothing new is stored. Reply and decision routes."""
    return next((r for r in c.get("replies", []) if r.get("author") == author
                 and r.get("text") == text and "sent_at" in r and _note_unsent(c, r)), None)


_ANSWER_LABELS = {"accept": "Accepted", "reject": "Rejected", "changes": "Changes requested", "comment": "Answered in words", "select": "Selected",
                  "reopen": "Reopened"}


def _round_words(answers: list[dict], cards: list[dict], authors: set[str]) -> dict:
    """(card id, is it a reopen) -> what this round holds of the card: the choice, then each note, in their exact words.
    Call before anything is marked sent."""
    cards_by_id, words = {c["id"]: c for c in cards}, {}
    for a in answers:
        card, verdict = cards_by_id[a["comment_id"]], a.get("verdict")
        decision = answer_of(card)
        chosen = decision.get("round_pending") and verdict != "reopen"
        # A round's text of an answer has the notes in it, and falls silent about an Accept without words.
        text = str((decision if chosen or verdict not in ("comment", "reopen") else a).get("text") or "")
        if verdict == "select":
            text = re.sub(r"^Selected:\s*", "", text)
        label = _ANSWER_LABELS.get(verdict, "")
        choice = label + ": " + text if text and verdict in ("accept", "reject", "changes", "reopen") else text or label
        words[a["comment_id"], verdict == "reopen"] = "\n\n".join([choice, *(_unsent_notes(card, authors) if chosen else [])])
    return words


def _sent_line(card: dict, said: str) -> dict:
    """The receipt line of a card the sending tab did not list."""
    from .categories import comment_category
    title = ((card.get("finding") or {}).get("title") or (card.get("decision_request") or {}).get("prompt")
             or ("General feedback" if str(card.get("anchor_id") or "").startswith("general:") else str(card.get("text") or "").split("\n")[0]))
    number = f"#{card['number']} · " if card.get("number") else ""
    return {"cat": comment_category(card), "label": (number + str(title))[:300], "answer": said[:600],
            **({"doc": card["doc"]} if card.get("doc") else {})}


def _sent_lines(send: dict, held: set, words: dict, store: dict, cards: list[dict], edits: list[dict] = ()) -> tuple[dict, dict]:
    """(what History keeps of the summary, the cards whose line is left out: `gone_ids`, this round has nothing of the
    question; `unlisted_ids`, it has another copy of it, without these words).
    A tab may be behind: a line that names its card says what the round holds, not what the tab believed, and what goes
    out of `cards` and of the Library's `edits` without a line gets one.
    em5q H4: lines of cards held back are left out too; ids are never stored."""
    if "receipt" not in send:
        return send, {"gone_ids": [], "unlisted_ids": []}
    places = _places(store, {line["id"] for line in send["receipt"] if line.get("id")} | {cid for cid, _ in words})
    numbers = {cid: place[2] for cid, place in places.items()}
    lines = [dict(line) for line in send["receipt"] if line.get("id") not in held]
    # Each part of the round stands in one line: first that of the very card, then, of what is left, that of another copy.
    left, took = dict(words), {}
    for copy in (False, True):
        for swapped in (False, True):  # an answer where the tab had a reopen, or the other way round
            for i, line in enumerate(lines):
                cid = line.get("id")
                if i in took or cid not in numbers:
                    continue
                kind = (line["cat"] == "findings" and str(line.get("answer") or "").startswith("Reopened")) != swapped
                key = (cid, kind) if not copy else next(
                    (k for k in left if k[1] == kind and numbers[cid] is not None and numbers.get(k[0]) == numbers[cid]), None)
                if key in left:
                    took[i] = left.pop(key)
    named = {lines[i]["id"] for i in took}
    said_already = {(places[lines[i]["id"]], said) for i, said in took.items()}
    # A line of general feedback or of a comment just posted names no card yet: its words are its card's.
    unnamed = [str(line.get("answer") or "").strip() for line in lines if str(line.get("id") or "").startswith(("gf:", "pending-"))]
    edited = {"copy:" + e["block_id"]: {"cat": "library", "label": e["title"][:300] or e["block_id"], "answer": "Approved" if e["status"] == "approved" else "Edited"} for e in edits}
    # A page from before lines had ids cannot tell what it listed.
    if any(not line.get("id") for line in lines):
        left, unlisted_edits = {}, []
    else:
        unlisted_edits = [line for key, line in edited.items() if key not in {line["id"] for line in lines}]
    kept, gone, unlisted = [], [], []
    for i, line in enumerate(lines):
        cid = line.pop("id", None)
        # General feedback and a comment still being saved at the press name no card yet: their lines stay.
        if cid and i not in took and cid not in edited and not cid.startswith(("gf:", "pending-")):
            if cid not in named:
                # A draft on an older copy goes with the newest one (feedbackTarget) and stands in that line.
                same = [said for (k, _), said in words.items() if numbers.get(cid) is not None and numbers.get(k) == numbers[cid]]
                if not same:
                    gone.append(cid)
                elif not any(str(line.get("answer") or "") in said for said in same):
                    unlisted.append(cid)
            continue
        if took.get(i):
            line["answer"] = took[i][:600]
        kept.append(line)
    by_id = {c["id"]: c for c in cards}
    for (cid, _), said in left.items():
        if (text := said[:600].strip()) in unnamed:
            unnamed.remove(text)
        elif numbers.get(cid) is None or (places[cid], said) not in said_already:  # else: another copy's line says it
            kept.append(_sent_line(by_id[cid], said))
    return {**send, "receipt": kept + unlisted_edits}, {"gone_ids": gone, "unlisted_ids": unlisted}


def _newest_unsent_answer(lineage: list) -> dict | None:
    """em5q: the copy holding the reviewer's newest unsent answer, words or choice; only that one may carry.
    A choice does not carry when another reviewer's unsent note would then be stuck behind it (as on 484f494)."""
    pending = [c for c in lineage if (c.get("decision") or {}).get("round_pending")]
    # shortcut: times are whole seconds, so two answers saved within one second are ordered by
    # lineage (the later copy wins), not by when they were saved; both stay stored. Upgrade: a write sequence.
    newest = max(reversed(pending), key=lambda c: _iso_timestamp(c["decision"].get("ts")), default=None)
    if newest and newest["decision"].get("verdict") != "comment" and any(
            r.get("author") != newest["decision"].get("by") for c in lineage for r in _reviewer_notes(c) if _note_unsent(c, r)):
        return None
    return newest


def _carry_unsent_feedback(prior: dict, fresh: dict, newest: bool = True) -> None:
    """A reissued number keeps unsent words; an unsent choice follows only the
    same question (`_same_question`), with its own evidence record. A changed
    question keeps the choice with the evidence it answered. Only the `newest`
    unsent answer of the lineage carries; older ones stay, their notes carry."""
    if type(prior.get("number")) is not int or prior["number"] != fresh.get("number"):
        return
    decision = prior.get("decision") or {}
    answer = newest and decision.get("round_pending") and (decision.get("verdict") == "comment" or _same_question(prior, fresh))
    if answer and fresh.get("decision"):
        return
    notes = [r for r in _reviewer_notes(prior) if _note_unsent(prior, r)]
    if answer:
        # The message the decision route wrote with this answer: the last at its time.
        notes += [r for r in prior.get("replies", []) if r not in notes
                  and _note_unsent(prior, r) and r.get("author") == decision.get("by")
                  and r.get("ts") == decision.get("ts") and _GENERATED_REPLY.match(str(r.get("text", "")))][-1:]
    if not notes and not answer:
        return
    remember(fresh, decision.get("by") if answer else notes[0]["author"])
    fresh.setdefault("replies", []).extend(notes)
    prior["replies"] = [r for r in prior.get("replies", []) if r not in notes]
    if answer:
        submitted = comment_view(prior) or {}
        prior["decision"] = submitted.get("decision")
        fresh["decision"] = decision
        if decision.get("verdict") == "accept":  # the accepted state goes with the Accept; the old card keeps the one it was sent with
            fresh["status"] = "user_confirmed"
            if prior.get("status") == "user_confirmed":
                prior["status"] = submitted.get("status") or "open"
        if prior.get("status", "open") == "open":  # a card the agent resolved keeps its status and explanation
            prior.update(status="user_confirmed" if submitted.get("status") == "user_confirmed" else "addressed_by_agent",
                         response_text=f"Asked again in {fresh['version']}.")


def _same_question(a: dict, b: dict) -> bool:
    """Same prompt and choices (label and consequence by id, any order); a reworded context or evidence is not a new question."""
    def key(card):
        dr = card.get("decision_request") if isinstance(card.get("decision_request"), dict) else {}
        options = sorted(json.dumps([o.get("id"), o.get("label"), o.get("consequence")] if isinstance(o, dict) else o)
                         for o in dr.get("options") or [])
        return str(dr.get("prompt") or "").strip(), options, dr.get("consequences"), dr.get("item_id"), dr.get("catalog")
    return bool(key(a)[0]) and key(a) == key(b)


def _sent_decision(card: dict) -> dict:
    """The answer the agent has; an unsent or discarded pick is still the reviewer's draft."""
    decision = (comment_view(card) or {}).get("decision")
    if not (isinstance(decision, dict) and decision.get("verdict")):
        return {}
    # Before agent_snapshot, a discarded first pick stayed on the card unmarked: require a send.
    if ("agent_snapshot" not in card and not decision.get("delivery_id")
            and not (card.get("flagged_for_session") and str(card.get("flagged_at") or "") >= str(decision.get("ts") or ""))):
        return {}
    return decision


def _decision_key(decision: dict):
    # Older reply-made answers carry no id.
    return (decision.get("id"), decision.get("by"), decision.get("ts"), decision.get("verdict")) if decision else None


def _share_answer(answered: dict, card: dict) -> bool:
    """A sent answer also answers another copy of the same numbered question, so it is never asked twice."""
    decision = _sent_decision(answered)
    if (not decision or type(card.get("number")) is not int or card["number"] != answered.get("number")
            or not _same_question(answered, card)):
        return False
    decision = {**decision, "inherited": True}  # review history lists the original submission once
    # Legacy notes date-compare against flagged_at, which is about to move: track them explicitly.
    for reply in _reviewer_notes(card):
        if "sent_at" not in reply and _note_unsent(card, reply):
            reply["sent_at"] = None
    own = card.get("decision") if isinstance(card.get("decision"), dict) else {}
    if own.get("round_pending"):  # the draft stays on top until Send or Discard
        card.setdefault("decision_history", []).append(json.loads(json.dumps(decision)))
    else:
        if own.get("verdict") and _decision_key(own) != _decision_key(_sent_decision(card)):
            card.setdefault("decision_history", []).append(dict(own, discarded=True))
        card["decision"] = json.loads(json.dumps(decision))
        if card.get("status") in ("open", "user_confirmed"):
            card["status"] = "user_confirmed" if decision["verdict"] == "accept" else "open"
    card.update({k: answered[k] for k in ("flagged_for_session", "flagged_at", "flagged_by", "delivery_id") if k in answered})
    snapshot = card.get("agent_snapshot")
    if isinstance(snapshot, dict):  # unsent notes stay hidden; the sent answer does not
        snapshot["decision"] = json.loads(json.dumps(decision))
        if snapshot.get("status") in ("open", "user_confirmed"):
            snapshot["status"] = "user_confirmed" if decision["verdict"] == "accept" else "open"
    return True


def _published_after(a: dict, b: dict, order: dict) -> bool:
    """order: version -> its place in the page's publication history."""
    if a.get("version") in order and b.get("version") in order and a["version"] != b["version"]:
        return order[a["version"]] > order[b["version"]]
    return str(a.get("created_at") or "") > str(b.get("created_at") or "")


def _later_copies(store: dict, card: dict, order: dict) -> list[dict]:
    from .cold import anchor_items
    root = card.get("origin_id") or card["id"]
    return anchor_items(store, card.get("anchor_id"), lambda c: (
        c is not card and (c.get("origin_id") or c["id"]) == root and c.get("doc") == card.get("doc")
        and c.get("number") == card.get("number") and _published_after(c, card, order) and _is_live_card(c)))


def _unanswered_copies(store: dict, card: dict, order: dict) -> list[dict]:
    """Newer live copies of this card's question that its next sent answer also answers.

    Call before the answer is committed: a copy holding the answer it replaces is refreshed too."""
    replaced = _decision_key(_sent_decision(card))
    def takes(c):
        sent = _decision_key(_sent_decision(c))
        return sent is None or sent == replaced
    return [c for c in _later_copies(store, card, order) if takes(c) and _same_question(c, card)]


def _give_up_unsent(store: dict, card: dict, authors: set[str], order: dict) -> None:
    """#40100: `authors` just answered `card`; their unsent answer on another copy of this question (or one given
    on this very card, which a publication took along) goes to that copy's history. No note moves."""
    from .cold import anchor_items
    def gives_up(c):
        d = c.get("decision")
        if c is card or c.get("status") == "archived" or not (isinstance(d, dict) and d.get("round_pending") and d.get("by") in authors):
            return False
        if not all(isinstance(c.get(key, []), list) for key in ("replies", "decision_history")):  # oddly stored: left alone
            return False
        given_here = card.get("version") and isinstance(d.get("evidence"), dict) and d["evidence"].get("version") == card["version"]
        return ((c.get("origin_id") or c["id"]) == (card.get("origin_id") or card["id"]) and c.get("doc") == card.get("doc")
                and type(c.get("number")) is int and c["number"] == card.get("number") and bool(given_here or _same_question(c, card)))
    for other in anchor_items(store, card.get("anchor_id"), gives_up):
        sent = comment_view(other) or {}
        other["decision_history"] = [h for h in other.get("decision_history") or [] if h != sent.get("decision")] + [other["decision"]]
        # The message the decision route wrote with an unsent answer only repeats it; left there, it would still go.
        gone = [d for d in other["decision_history"] if isinstance(d, dict) and d.get("round_pending")]
        other["replies"] = [r for r in other.get("replies", []) if not (
            isinstance(r, dict) and _GENERATED_REPLY.match(str(r.get("text", ""))) and _note_unsent(other, r)
            and any((r.get("author"), r.get("ts")) == (d.get("by"), d.get("ts")) and str(d.get("text") or "") in r["text"] for d in gone))]
        other["decision"] = sent.get("decision")
        if other.get("status") in ("open", "user_confirmed"):  # a card the agent resolved keeps its status and explanation
            other["status"] = sent.get("status") or "open"
            if not other["decision"] and _published_after(card, other, order):
                other.update(status="addressed_by_agent", response_text=f"Asked again in {card['version']}.")


def _inheriting_copies(store: dict, card: dict, order: dict) -> list[dict]:
    """Newer copies that show this card's sent answer; they follow its resolution."""
    sent = _decision_key(_sent_decision(card))
    return [c for c in _later_copies(store, card, order) if sent and _sent_decision(c).get("inherited")
            and _decision_key(_sent_decision(c)) == sent]


def _push_answers(comments: list[dict], authors: set[str] | None = None) -> list[dict]:
    """History answers for pushed comments: every unsent human word on each."""
    from .categories import comment_category
    answers = []
    for comment in comments:
        decision = answer_of(comment)
        replies = comment.get("replies") if isinstance(comment.get("replies"), list) else []
        human_replies = [reply for reply in replies
                         if isinstance(reply, dict) and not reply.get("discarded_at") and not str(reply.get("author", "")).startswith("agent:")
                         and (authors is None or reply.get("author") in authors)]
        reply = max(human_replies, key=lambda r: _iso_timestamp(r.get("ts")), default={})
        notes = _unsent_notes(comment, authors)
        if notes and comment.get("decision_request"):
            decision = {"verdict": "comment", "text": "\n\n".join(notes), "by": reply.get("author")}
        elif _iso_timestamp(reply.get("ts")) > _iso_timestamp(decision.get("ts")):
            decision = {"verdict": "comment", "text": "\n\n".join(notes) or reply.get("text", ""), "by": reply.get("author")}
        if own := _own_words(comment, authors):
            decision = {"verdict": "comment", "text": "\n\n".join([own, *notes]), "by": reply.get("author") or comment.get("author")}
        target = comment.get("target") if isinstance(comment.get("target"), dict) else {}
        answers.append({"comment_id": comment["id"], "number": comment.get("number"),
            **({key: target[key] for key in ("image", "image_src") if isinstance(target.get(key), str)}
               if isinstance(target.get("image"), str) else {}),
            "category": comment_category(comment),
            "prompt": (comment.get("decision_request") if isinstance(comment.get("decision_request"), dict)
                       else {}).get("prompt", ""),
            "verdict": decision.get("verdict", "comment"),
            "text": decision.get("text") or reply.get("text") or comment.get("text", ""),
            "by": decision.get("by") or reply.get("author") or comment.get("author")})
    return answers


def _only_moved(comment: dict) -> bool:
    """The edit time of the reviewer's own comment is that of a moved pin: up to 2.43.6 a move set it, which then sent the
    old words again. Not when they opened the comment again since it went out: the agent still sees it as handled.
    Releases before November 2026 kept no agent_snapshot, but the time of a resolution and the agent's explanation. That has
    no time; in doubt the comment goes, as it did."""
    move, seen = comment.get("reanchor"), comment.get("agent_snapshot")
    if isinstance(seen, dict):
        handled = seen.get("status", "open") != "open"
    else:
        handled = bool(comment.get("response_text") or comment.get("resolved_at")
                       and _iso_timestamp(comment["resolved_at"]) >= _iso_timestamp(comment.get("flagged_at")))
    return (human(comment.get("author")) and isinstance(move, dict) and move.get("strategy") == "manual-repin"
            and abs(_iso_timestamp(comment.get("edited_at")) - _iso_timestamp(move.get("ts"))) <= 2
            and not (handled and comment.get("status") == "open"))


def _comment_needs_push(comment: dict, authors: set[str] | None = None) -> bool:
    """Server-side mirror of shell.js needsPush().

    The toolbar badge promises to send only open comments with activity newer
    than their last push. Keep the write route on the same contract so an
    active session is not repeatedly notified about every older open comment.
    """
    decision = answer_of(comment)
    if comment.get("round_pending") or decision.get("round_pending"):
        return False
    if comment.get("status") == "archived":
        return False
    if comment.get("status") != "open" and not _unsent_notes(comment, authors) and not _own_edited(comment, authors):
        return False
    if authors is not None and human(comment.get("author")) and comment.get("author") not in authors and not comment.get("flagged_for_session"):
        return False
    flagged_at = _iso_timestamp(comment.get("flagged_at"))
    latest = 0.0
    if not str(comment.get("author") or "").startswith("agent:") and (authors is None or comment.get("author") in authors):
        latest = _iso_timestamp(comment.get("created_at"))
    if not _only_moved(comment) and not str(comment.get("edited_by") or comment.get("author") or "").startswith("agent:") and (authors is None or (comment.get("edited_by") or comment.get("author")) in authors):
        latest = max(latest, _iso_timestamp(comment.get("edited_at")))
    for reply in comment.get("replies") if isinstance(comment.get("replies"), list) else []:
        if (isinstance(reply, dict) and not reply.get("discarded_at") and not str(reply.get("author") or "").startswith("agent:")
                and (authors is None or reply.get("author") in authors)):
            latest = max(latest, _iso_timestamp(reply.get("ts")))
    if decision and not str(decision.get("by") or "").startswith("agent:") and (authors is None or decision.get("by") in authors):
        latest = max(latest, _iso_timestamp(decision.get("ts")))
    if _unsent_notes(comment, authors) or _own_edited(comment, authors):
        return True
    return bool(latest) and (not comment.get("flagged_for_session") or latest > flagged_at)


# ── decision_request validation (shared by POST create, PUT, batch) ──────
# v2.19 schema (all optional except prompt):
#   prompt, context, recommendation, options (strings or {id,label,
#   consequence,style}), consequences {accept,reject}, evidence [{label,
#   anchor}], impact low|medium|high, blocking bool, requested_at (server-set).
# The serialized cap is enforced HERE and surfaced as HTTP 413 — the old
# 2048-byte check silently dropped an oversized request and still returned
# 200, which left agents believing a card had been posed when it had not.
_DECISION_REQUEST_CAP = 8192
_DECISION_IMPACTS = ("low", "medium", "high")


class DecisionRequestError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _can_withdraw(comment: dict) -> bool:
    """Only an agent's open question with no reviewer content is disposable."""
    return bool(
        str(comment.get("author") or "").startswith("agent:")
        and comment.get("status", "open") == "open"
        and comment.get("decision_request")
        and not (comment.get("decision") or {}).get("verdict")
        and not any(not str(reply.get("author") or "").startswith("agent:")
                    for reply in comment.get("replies") or [])
    )


def _withdraw_decision(comment: dict, reason: str, author: str) -> None:
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise DecisionRequestError("withdrawal reason must be nonempty text of at most 2000 characters")
    if not _can_withdraw(comment):
        raise DecisionRequestError("only open, unanswered agent questions can be withdrawn", status=409)
    comment["withdrawn"] = {"reason": reason.strip(), "ts": _now_iso(), "by": author,
                            "decision_request": comment.pop("decision_request")}
    comment["status"] = "addressed_by_agent"


def _normalize_item_number(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise DecisionRequestError("number must be a positive integer")
    return value


def _pin_item_numbers(store: dict, extra=None) -> dict[str, int | str]:
    """Pin displayed labels on a mutable store or its browser response copy.

    `extra`: cold items the labels depend on (cold.phantoms), never pinned."""
    from .cli import _item_numbers, _iter_comments
    numbers = _item_numbers(store, extra=extra)
    # Pin legacy labels before a new maximum can move their fallback numbers.
    for _, other in _iter_comments(store, include_archived=True):
        shown = numbers.get(other.get("id"))
        if type(shown) is int and not (type(other.get("number")) is int and other["number"] > 0):
            other["number"] = shown
            if isinstance(other.get("agent_snapshot"), dict):
                other["agent_snapshot"] = {**other["agent_snapshot"], "number": shown}
    return numbers


_LEADING_NUMBER = re.compile(r"^\s*(?:Q|#)\s*\d+[\s:.\-—–]*", re.IGNORECASE)


def _prompt_keys(comment: dict) -> set[str]:
    """shell.js promptKey, with and without a leading Q<n> (displayPrompt drops it when it matches the label)."""
    ask = comment.get("decision_request")
    prompt = str(ask.get("prompt") or "") if isinstance(ask, dict) else ""
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()  # noqa: E731  (shell.js normText)
    doc = str(comment.get("doc") or "") + "\n"
    return {doc + norm(p) for p in (prompt, _LEADING_NUMBER.sub("", prompt, count=1)) if norm(p)}


def _card_anchors(body) -> set[str] | None:
    """Anchors of the question cards baked into a version's body (adapter.js `.card[data-anchor-id]`); None if unreadable.

    `body` returns the version file's path (it may refuse with ValueError)."""
    try:
        markup = body().read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    return {m for tag in re.findall(r"<[a-zA-Z][^>]*\bclass=['\"][^'\"]*\bcard\b[^>]*>", markup)
            for m in re.findall(r"data-anchor-id=['\"]([^'\"]+)", tag)}


_BODY_ANCHORS: dict = {}


def _review_docs(artifact_dir: Path, meta: dict) -> dict:
    """The page view's Review document (see _page_store), body anchors cached by the file's stat."""
    current = meta.get("current")
    published = [h.get("version") for h in meta.get("history") or [] if isinstance(h, dict) and h.get("version")]
    try:
        path = _version_file(artifact_dir, current)
        st = path.stat()
        key = (str(path), st.st_ino, st.st_size, st.st_mtime_ns)
    except (OSError, ValueError):
        key = None
    hit = _BODY_ANCHORS.get(str(artifact_dir))
    if key is not None and hit and hit[0] == key:
        anchors = hit[1]
    else:
        anchors = _card_anchors(lambda: _version_file(artifact_dir, current))
        if key is not None:
            _BODY_ANCHORS[str(artifact_dir)] = (key, anchors)
    return {"review": (current, published, anchors)}


# uzd: pure, and re-run on every /content read of the same version (~30-45 ms each on FLD).
_content_document = functools.lru_cache(maxsize=4)(build_content_document)


@functools.lru_cache(maxsize=4)
def _implicit_asks(source: str) -> tuple:
    from .pagegen import implicit_ask_anchors
    return tuple(implicit_ask_anchors(source))


def _plan_stamps(artifact_dir: Path) -> tuple | None:
    """Fingerprint plan metadata even when the comment store is unchanged."""
    return _once(("plans", str(artifact_dir)), lambda: _take_plan_stamps(artifact_dir))


def _take_plan_stamps(artifact_dir: Path) -> tuple | None:
    from .categories import safe_path

    stamps = []
    try:
        entries = os.scandir(safe_path(artifact_dir, "plans"))
    except ValueError:
        return None
    except OSError:
        return ()
    with entries:
        for entry in entries:
            if entry.is_symlink():
                stamps.append((entry.name, None))
            elif entry.is_dir(follow_symlinks=False):
                if (stamp := _metadata_stamp(Path(entry.path) / "meta.json")) is not None:
                    stamps.append((entry.name, stamp))
    return tuple(sorted(stamps))


def _plan_docs(artifact_dir: Path, store: dict) -> dict:
    """{"plan:<id>": (current, published versions in order, body card anchors)} for the plans the store has comments on."""
    from .categories import _json, safe_path, validate_plan_id
    from .cold import KEY, Hot
    docs = {c.get("doc") for area in ("anchors", "archived") for items in (store.get(area) or {}).values()
            if isinstance(items, list) for c in items if isinstance(c, dict) and str(c.get("doc") or "").startswith("plan:")}
    if isinstance(store, Hot) and store.index is not None and KEY in store:
        docs |= store.index.plan_docs()
    out = {}
    for doc in docs:
        try:
            plan = validate_plan_id(doc[5:])
            meta_path = safe_path(artifact_dir, f"plans/{plan}/meta.json")
        except (OSError, ValueError):
            continue
        # Reused while the plan's meta.json and current body are unchanged: a save reads neither (stat only).
        key = (str(artifact_dir), doc)
        hit = _PLAN_DOCS.get(key)
        stamp = (_file_stat(meta_path), hit and hit[2] and _file_stat(hit[2]))
        if hit and hit[0] == stamp:
            value = hit[1]
        else:
            try:
                meta = _json(meta_path, {})
            except (OSError, ValueError):
                continue
            history = [h.get("version") for h in meta.get("history") or [] if isinstance(h, dict) and h.get("version")]
            current = meta.get("current")
            value, body, body_stat = None, None, None
            if current in history:
                try:
                    body = safe_path(artifact_dir, f"plans/{plan}/versions/{current}.html")
                except ValueError:
                    pass
                body_stat = body and _file_stat(body)  # before the read: a later edit misses the cache
                value = (current, history, _card_anchors(functools.partial(safe_path, artifact_dir, f"plans/{plan}/versions/{current}.html")))
            _PLAN_DOCS[key] = ((stamp[0], body_stat), value, body)
        if value is not None:
            out[doc] = value
    return out


_PLAN_DOCS: dict = {}  # (page dir, "plan:<id>") -> ((meta.json stat, body stat), document, body path)


def _file_stat(path):
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _item_stamp(area: str, anchor: str, comment: dict) -> bytes:
    # Legacy label pinning and the agent's saved view can change without reviewer activity.
    fields = {k: v for k, v in comment.items() if k not in ("number", "agent_snapshot")}
    body = json.dumps([area, anchor, fields], ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    return hashlib.blake2b(body, digest_size=12).digest()


def _answered_question(c: dict) -> bool:
    d = c.get("decision") if isinstance(c.get("decision"), dict) else {}
    return bool(c.get("decision_request") and (d.get("verdict") or any(
        isinstance(h, dict) and h.get("verdict") for h in c.get("decision_history") or [])))


def _page_rules(docs: dict) -> types.SimpleNamespace:
    """What the page view (view=page) asks of one item, for these documents (see _page_store)."""
    from .categories import comment_category, comment_needs_reviewer
    orders = {key: {v: i for i, v in enumerate(versions)} for key, (_, versions, _) in docs.items()}

    def doc_of(c):
        category = comment_category(c)
        return "review" if category == "review" else c.get("doc") if category == "plans" and c.get("doc") in docs else None

    def newer(c):
        key = doc_of(c)
        order, current = orders.get(key, {}), docs.get(key, (None,))[0]
        return c.get("version") in order and current in order and order[c["version"]] > order[current]

    def hot(c):
        key = doc_of(c)
        if key is None or c.get("version") == docs[key][0]:
            return True
        d = c.get("decision") if isinstance(c.get("decision"), dict) else {}
        if c.get("round_pending") or d.get("round_pending") or d.get("pending"):
            return True
        if c.get("decision_request") and not d.get("verdict") and c.get("status") not in ("archived", "resolved_in_version", "addressed_by_agent"):
            return True  # shell.js isUnresolvedDecision: follows the reviewer to every version
        if c.get("status") == "open" and comment_needs_reviewer(c):
            return True  # the agent replied last: under Needs you on every version
        replies = c.get("replies") if isinstance(c.get("replies"), list) else []
        return any(isinstance(r, dict) and "sent_at" in r and not r["sent_at"] for r in replies) or _comment_needs_push(c)

    def card(c, aid):
        """The document whose body question card on `aid` could show this item, else None."""
        key = doc_of(c)
        if key is None or not c.get("decision_request") or newer(c):
            return None
        anchors = docs[key][2]
        return key if anchors is None or aid in anchors else None

    def listed(c):
        """On a published version of its document (so shown to the reviewer: review_versions.visible_store)."""
        return c.get("version") in orders.get(doc_of(c), {})

    review = docs.get("review")
    published = {*review[1], review[0]} - {None} if review else set()

    def visible(c):
        """review_versions.visible_store, or more when the page has no published version."""
        return (not published or not c.get("version") or bool(c.get("doc")) or comment_category(c) != "review"
                or c["version"] in published)

    return types.SimpleNamespace(doc_of=doc_of, newer=newer, hot=hot, card=card, listed=listed, visible=visible)


def _page_keep(store: dict, docs: dict, rules=None) -> set:
    """id() of every item the page view shows."""
    rules = rules or _page_rules(docs)
    areas = {area: [(aid, c) for aid, items in (store.get(area) or {}).items() if isinstance(items, list)
                    for c in items if isinstance(c, dict)] for area in ("anchors", "archived")}
    keep = {id(c) for items in areas.values() for _, c in items if rules.hot(c)}
    # "You answered this on …" reads earlier sent answers to the same prompt.
    asked = set().union(*(_prompt_keys(c) for items in areas.values() for _, c in items if id(c) in keep and c.get("decision_request")))
    # The body's question cards show the first live (else the last archived) question on their anchor.
    first, last = {}, {}
    for area, target in (("anchors", first), ("archived", last)):
        for aid, c in areas[area]:
            key = rules.card(c, aid)
            if key is not None and (area == "archived" or (key, aid) not in target):
                target[key, aid] = c
    keep |= {id(c) for c in first.values()} | {id(c) for at, c in last.items() if at not in first}
    for items in areas.values():
        for _, c in items:
            if id(c) not in keep and _answered_question(c) and _prompt_keys(c) & asked:
                keep.add(id(c))
    return keep


def _store_json(store: dict) -> bytes:
    """The store as json.dumps writes it, one anchor at a time: one call over the whole list (FLD: 49 MB)
    holds the interpreter, and with it every other request, until it is done."""
    def dump(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    def area(groups):
        return "{" + ",".join(f"{dump(aid)}:{dump(items)}" for aid, items in groups.items()) + "}"
    return ("{" + ",".join(f"{dump(k)}:{area(v) if k in ('anchors', 'archived') and isinstance(v, dict) else dump(v)}"
                           for k, v in store.items()) + "}").encode()


_RULES: list = [None]  # (documents, their _page_rules, their _docs_sig), the last ones asked for


def _rules_for(docs: dict) -> tuple:
    """(_page_rules, _docs_sig) of these documents, reused while they are unchanged."""
    hit = _RULES[0]
    if hit is None or hit[0] != docs:
        hit = _RULES[0] = (docs, _page_rules(docs), _docs_sig(docs))
    return hit[1], hit[2]


def _docs_sig(docs: dict) -> str:
    rows = sorted((key, current, list(versions), None if anchors is None else sorted(anchors))
                  for key, (current, versions, anchors) in docs.items())
    return hashlib.blake2b(json.dumps(rows).encode(), digest_size=12).hexdigest()


def _count_omitted(omitted: dict, rules, area: str, c: dict, n: int = 1) -> None:
    """Count one item the page view leaves out; n=-1 when it is added after all."""
    if rules.newer(c) or (area == "anchors" and c.get("withdrawn")):
        return
    left = omitted.setdefault(rules.doc_of(c), {"earlier": 0, "rest": 0, "rest_missing": 0})
    left["earlier"] += n
    if area == "anchors" and c.get("decision_request") and c.get("status") not in ("archived", "resolved_in_version"):
        left["rest"] += n
        left["rest_missing"] += 0 if isinstance(c.get("decision"), dict) and c["decision"].get("verdict") else n


def _page_store(store: dict, numbers: dict, docs: dict, cold_rows=()) -> dict:
    """The browser's first read (view=page): what each document's latest version shows and what a Send needs.

    `docs`: {"review" | "plan:<id>": (current version, published versions in
    order, anchors of its body's question cards or None)}. Settled Review and
    Plans feedback from older versions stays out; the shell reads the whole
    store (view=poll) when Earlier feedback, Not in this Send, History or an
    older version is opened. `omitted` counts what was left out per document
    for those headers. Library, Findings and plans without a readable meta come whole.
    `cold_rows`: (document, rest, rest missing) for each cold item (cold.py), all left out.
    """
    rules = _page_rules(docs)
    keep = _page_keep(store, docs, rules)
    omitted = {}
    out = {area: {} for area in ("anchors", "archived")}
    for area in out:
        for aid, items in (store.get(area) or {}).items():
            for c in items if isinstance(items, list) else ():
                if not isinstance(c, dict):
                    continue
                if id(c) in keep:
                    out[area].setdefault(aid, []).append(c)
                else:
                    _count_omitted(omitted, rules, area, c)
    for doc, rest, missing in cold_rows:
        left = omitted.setdefault(doc, {"earlier": 0, "rest": 0, "rest_missing": 0})
        left["earlier"] += 1
        left["rest"] += rest
        left["rest_missing"] += missing
    shown = [c["id"] for items in out.values() for cs in items.values() for c in cs if c.get("id") in numbers]
    # approved_plans is the server's approval catalog; the browser never reads it (FLD: 75 KB).
    return {**{k: v for k, v in store.items() if k not in ("approved_plans", "cold")}, **out, "partial": True, "omitted": omitted,
            "numbers": {cid: numbers[cid] for cid in shown},
            "number_max": max((n for n in numbers.values() if type(n) is int), default=0)}


def _assign_item_number(store: dict, comment: dict, number: int | None = None, *, existing=False) -> None:
    """Reserve labels under the store lock, including archived/legacy labels."""
    from .cli import _iter_comments
    from .cold import has_id, numbered, phantoms
    numbers = _pin_item_numbers(store, phantoms(store, () if number is None else (number,)))
    next_number = max((n for n in numbers.values() if type(n) is int), default=0) + 1
    if not existing and (comment["id"] in numbers or has_id(store, comment["id"])):
        raise DecisionRequestError(f"comment id {comment['id']} is already used", 409)
    if existing and number is not None and number == comment.get("number"):
        return
    if number is None:
        previous = comment.get("number") or numbers.get(comment["id"])
        comment["number"] = previous if type(previous) is int and previous > 0 else next_number
        return
    cold = numbered(store, number)
    for _, other in [*_iter_comments(store), *((aid, c) for area, aid, c in cold if area == "anchors")]:
        same_question = (other.get("anchor_id") == comment.get("anchor_id")
                         and other.get("doc") == comment.get("doc")
                         and (other.get("status") in ("archived", "resolved_in_version")
                              or (comment.get("origin_id") and (other.get("origin_id") or other.get("id")) == comment["origin_id"])))
        if (other.get("id") != comment["id"] and not same_question
                and (numbers.get(other.get("id")) == number or other.get("number") == number)):
            raise DecisionRequestError(f"card number {number} is already used by {other['id']} on {other.get('version', '?')}; use #{next_number}", 409)
    archived = store.get("archived") or {}
    values = archived.values() if isinstance(archived, dict) else archived if isinstance(archived, list) else []
    for value in [*values, [c for area, _, c in cold if area == "archived"]]:
        for other in [value] if isinstance(value, dict) else value if isinstance(value, list) else []:
            if isinstance(other, dict) and (numbers.get(other.get("id")) == number or other.get("number") == number):
                raise DecisionRequestError(f"card number {number} is reserved by archived comment {other.get('id')} on {other.get('version', '?')}; use #{next_number}", 409)
    comment["number"] = number


def _decision_request_changed(old: Any, new: Any) -> bool:
    """True when two decision_requests pose different questions.

    requested_at is stamped on every `ask`, so it never counts as a change; keep_evidence is bookkeeping.
    """
    def _question(dr: Any) -> Any:
        if not isinstance(dr, dict):
            return dr
        return {k: v for k, v in dr.items() if k not in ("requested_at", "keep_evidence")}
    return _question(old) != _question(new)


def _normalize_decision_request(dr: Any) -> dict:
    """Validate an incoming decision_request and stamp requested_at.

    Raises DecisionRequestError(status=400) on a malformed shape and
    (status=413) when the serialized form exceeds _DECISION_REQUEST_CAP.
    Returns a fresh dict (never the caller's object).
    """
    if not isinstance(dr, dict):
        raise DecisionRequestError("decision_request must be an object")
    out = dict(dr)
    prompt = out.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise DecisionRequestError("decision_request.prompt is required")
    out["prompt"] = prompt.strip()
    if "context" in out and out["context"] is not None and not isinstance(out["context"], str):
        raise DecisionRequestError("decision_request.context must be a string")
    if "options" in out and out["options"] is not None:
        opts = out["options"]
        if not isinstance(opts, list):
            raise DecisionRequestError("decision_request.options must be a list")
        for o in opts:
            if isinstance(o, str):
                continue
            if isinstance(o, dict) and isinstance(o.get("id"), str) and o["id"]:
                continue
            raise DecisionRequestError("decision_request.options entries must be strings or {id,...} objects")
    if "consequences" in out and out["consequences"] is not None and not isinstance(out["consequences"], dict):
        raise DecisionRequestError("decision_request.consequences must be an object")
    if "evidence" in out and out["evidence"] is not None:
        ev = out["evidence"]
        if not isinstance(ev, list) or any(not isinstance(e, dict) for e in ev):
            raise DecisionRequestError("decision_request.evidence must be a list of {label, anchor}")
    if "impact" in out and out["impact"] is not None and out["impact"] not in _DECISION_IMPACTS:
        raise DecisionRequestError("decision_request.impact must be low|medium|high")
    if "blocking" in out and out["blocking"] is not None and not isinstance(out["blocking"], bool):
        raise DecisionRequestError("decision_request.blocking must be a boolean")
    if "catalog" in out and not isinstance(out["catalog"], bool):
        raise DecisionRequestError("decision_request.catalog must be a boolean")
    if "keep_evidence" in out:
        if not isinstance(out["keep_evidence"], bool):
            raise DecisionRequestError("decision_request.keep_evidence must be a boolean")
        if not out["keep_evidence"] or out.get("catalog"):  # a filed card keeps its evidence anyway
            del out["keep_evidence"]
    if "item_id" in out:
        from .categories import validate_plan_id
        try:
            validate_plan_id(out["item_id"])
        except ValueError as exc:
            raise DecisionRequestError(str(exc)) from exc
    out["requested_at"] = _now_iso()
    try:
        size = len(json.dumps(out, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise DecisionRequestError("decision_request is not JSON-serializable")
    if size > _DECISION_REQUEST_CAP:
        raise DecisionRequestError(
            f"decision_request too large: {size} bytes > {_DECISION_REQUEST_CAP}", status=413)
    return out


def _decision_requested_event(comment: dict, author: str) -> dict:
    dr = comment.get("decision_request") or {}
    opts = dr.get("options")
    return {
        "event": "decision_requested",
        "comment_id": comment.get("id"),
        "anchor_id": comment.get("anchor_id"),
        "has_context": bool(dr.get("context")),
        "options_n": len(opts) if isinstance(opts, list) else 3,
        "prompt_len": len(dr.get("prompt") or ""),
        "by": author,
    }


def _decision_latency_s(comment: dict, now_iso: str) -> float | None:
    """Seconds between decision_request.requested_at and the verdict; None
    when the request predates v2.19 and carries no requested_at."""
    requested = _iso_timestamp((comment.get("decision_request") or {}).get("requested_at"))
    if not requested:
        return None
    return round(max(0.0, _iso_timestamp(now_iso) - requested), 1)


def _validate_store(raw: Any) -> dict:
    if not isinstance(raw, dict) or raw.get("schema_version") != 2:
        raise ValueError("expected a schema_version 2 comment store")
    raw.setdefault("anchors", {})
    raw.setdefault("archived", {})
    return raw


_STATUS_MAP = {
    "open": "open",
    "addressed": "addressed_by_agent",
    "addressed_by_agent": "addressed_by_agent",
    "resolved_in_version": "resolved_in_version",
    "user_confirmed": "user_confirmed",
    "confirmed": "user_confirmed",
    "archived": "archived",
    "resolved": "user_confirmed",
}


def _coerce_status(s: str) -> str:
    return _STATUS_MAP.get((s or "").lower(), "open")


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


_VERSION_ID = re.compile(r"v[0-9]{1,10}\Z", re.ASCII)
_AGENT_ID = re.compile(r"agent:[^\x00-\x1f\x7f]{1,128}\Z")


def _contained_path(artifact_dir: Path, relative: str, subtree: str | None = None) -> Path:
    """Resolve within both the artifact and the intended public subtree."""
    try:
        root = artifact_dir.resolve()
        if subtree and (root / subtree).is_symlink():
            raise ValueError("version directory must not be a symlink")
        parent = (root / subtree).resolve() if subtree else root
        parent.relative_to(root)
        target = (parent / relative).resolve()
        target.relative_to(parent)
        return target
    except (ValueError, OSError, RuntimeError) as exc:
        raise PermissionError("artifact path leaves its allowed directory") from exc


def _version_file(artifact_dir: Path, version: str, subtree: str = "versions") -> Path:
    if not isinstance(version, str) or not _VERSION_ID.fullmatch(version):
        raise ValueError("version must have form vNN")
    return _contained_path(artifact_dir, f"{version}.html", subtree)


def _version_has_anchor(artifact_dir: Path, version: str, anchor_id: str) -> bool:
    """True when a disposition points at a real anchor in the named version."""
    try:
        target = _version_file(artifact_dir, version)
        markup = target.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    pattern = re.compile(r"data-anchor-id=(['\"])" + re.escape(anchor_id) + r"\1")
    return bool(pattern.search(markup))


def _anchor_miss(artifact_dir: Path, version: str, anchor_id: str, what: str) -> bytes:
    """The 400 body for a disposition aimed at a missing anchor.

    A bare "not found" was the most common error agents hit on a new version:
    they guessed the anchor, or resolved before generating the version. The
    closest real anchors turn the retry into a copy, not a search.
    """
    body = {"error": f"{what} target anchor not found", "version": version, "anchor": anchor_id}
    try:
        target = _version_file(artifact_dir, version)
        markup = target.read_text(encoding="utf-8")
    except (OSError, ValueError):
        body["error"] = f"{what} target version {version} has no page yet — generate it first"
        return json.dumps(body).encode()
    anchors = re.findall(r"data-anchor-id=['\"]([^'\"]+)['\"]", markup)
    prefixed = [a for a in anchors if a.startswith(anchor_id + ":")][:3]
    body["closest"] = prefixed or difflib.get_close_matches(anchor_id, anchors, n=3, cutoff=0.5)
    return json.dumps(body).encode()


def _load_v2_store(path: Path) -> dict:
    """comments.json, validated; empty only when missing: any other read error raises store.Unreadable."""
    from .store import read_json_strict
    raw = read_json_strict(path)
    if raw is None:
        return {"schema_version": 2, "anchors": {}, "archived": {}}
    return _validate_store(raw)


# ────────────────────────────────────────────────────────────────────────────
# Seen/last-visit tracking (sidecar file, never touches comments.json)
# ────────────────────────────────────────────────────────────────────────────
_SEEN_LOCK = threading.Lock()


def _seen_path(artifact_dir: Path) -> Path:
    return artifact_dir / "seen.json"


def _load_seen(artifact_dir: Path) -> dict:
    p = _seen_path(artifact_dir)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_seen(artifact_dir: Path, data: dict) -> None:
    _atomic_write_json(_seen_path(artifact_dir), data)


def _author_key(author: str) -> str:
    """Sidecar dict key for an author identity. Empty/anonymous authors get
    a stable bucket so localStorage-only clients still get *something*
    server-side, but the real per-user signal is the identified email/agent
    id — 'anonymous' visits are intentionally pooled and low-value."""
    return author or "anonymous"


# ────────────────────────────────────────────────────────────────────────────
# Per-comment read-state tracking (sidecar file, never touches comments.json)
#
# Shape: { "<author_key>": { "<comment_id>": {"ts": iso, "sig": str} } }
# `sig` is a client-computed digest of the comment's activity-relevant fields
# (status, response_text, reply count, edited_at). A comment is "read" for a
# viewer only while its stored sig matches the live comment — any later agent
# response/status change makes the sigs diverge, which the shell renders as
# "NEW reply". Read-state is viewer bookkeeping, not comment data, so it
# lives in its own sidecar exactly like seen.json.
# ────────────────────────────────────────────────────────────────────────────
_READ_LOCK = threading.Lock()


def _read_state_path(artifact_dir: Path) -> Path:
    return artifact_dir / "read-state.json"


def _load_read_state(artifact_dir: Path) -> dict:
    p = _read_state_path(artifact_dir)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_read_state(artifact_dir: Path, data: dict) -> None:
    _atomic_write_json(_read_state_path(artifact_dir), data)


# ────────────────────────────────────────────────────────────────────────────
# Content hashing (per-version + per-anchor-group stamps for ↑NEW detection)
# ────────────────────────────────────────────────────────────────────────────
def _sha256_short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def compute_content_stamps(content_html: str) -> dict:
    """The whole-document hash the shell compares for ↑NEW. Per-section
    hashes were dropped: nothing read them, and on FLD they were 3 of the
    3.5 MB current.meta.json every poll re-reads."""
    return {"whole": _sha256_short(content_html)}


# ────────────────────────────────────────────────────────────────────────────
# NDJSON bus
# ────────────────────────────────────────────────────────────────────────────
def _monitor_project(bus_dir: Path | None) -> str:
    return bus_dir.name if bus_dir else "default"


def _monitor_offset_path(bus_dir: Path | None, slug: str) -> Path:
    return MONITOR_OFFSET_ROOT / _monitor_project(bus_dir) / f"{slug}.offset"


def _ensure_monitor_offset_baseline(bus_dir: Path | None, slug: str) -> None:
    """Create the shared delivery cursor before the first post-upgrade push.

    A monitor armed later can then replay the push without flooding the active
    session with the slug's entire historical bus.
    """
    if not bus_dir:
        return
    offset_path = _monitor_offset_path(bus_dir, slug)
    if offset_path.exists():
        return
    offset_path.parent.mkdir(parents=True, exist_ok=True)
    bus_file = bus_dir / f"{slug}.ndjson"
    size = bus_file.stat().st_size if bus_file.exists() else 0
    tmp = offset_path.with_suffix(".offset.tmp")
    tmp.write_text(str(size), encoding="utf-8")
    os.replace(tmp, offset_path)


def _active_monitor_leases(bus_dir: Path | None, slug: str) -> list[dict]:
    """Return live monitor leases for this exact project/slug bus.

    Dead leases are removed opportunistically. A lease is valid only while its
    process exists and its recorded bus path matches the server's bus.
    """
    if not bus_dir:
        return []
    lease_dir = MONITOR_ROOT / _monitor_project(bus_dir) / slug
    if not lease_dir.exists():
        return []
    expected_bus = str((bus_dir / f"{slug}.ndjson").resolve())
    leases = []
    for lease_path in lease_dir.glob("*.json"):
        try:
            lease = json.loads(lease_path.read_text(encoding="utf-8"))
            pid = int(lease.get("pid", 0))
            if str(Path(lease.get("bus_file", "")).resolve()) != expected_bus:
                raise ValueError("bus mismatch")
            os.kill(pid, 0)
            leases.append(lease)
        except Exception:
            try:
                lease_path.unlink()
            except OSError:
                pass
    return leases


def _active_monitor_count(bus_dir: Path | None, slug: str) -> int:
    return len(_active_monitor_leases(bus_dir, slug))


def _public_monitor_owner(lease: dict | None) -> dict | None:
    if not lease:
        return None
    return {
        "owner_session": lease.get("owner_session"),
        "owner_agent": lease.get("owner_agent"),
        "host": lease.get("host"),
        "started_at": lease.get("started_at"),
    }


# A reviewer notices a 1 s stall; warm reads and agent writes take 10-300 ms on FLD (perf-next), and a cold
# open on main 1-1.5 s. So a healthy server logs nothing, and any stall worth explaining logs one line.
SLOW_REQUEST_SECONDS = 1.0
SLOW_REQUEST_LINES = 1000  # per server process (~100 B each): a server stuck slow cannot fill the disk
_SLOW_LOG_LOCK = threading.Lock()
_STORE_VIEWS = ("page", "poll", "old")  # the only query value a slow line names
# Slow-line route labels. A path is named only when it is one of these routes; dynamic routes by their
# prefix; anything else is "other". Never a value from the path (preview tokens, card ids, file names).
_LOG_ROUTES = frozenset({
    "/", "/content", "/comments.json", "/current.meta.json", "/api/capabilities", "/api/poll", "/api/comments",
    "/api/comments/batch", "/api/seen", "/api/identity", "/api/share-link", "/api/copy", "/api/read-state",
    "/api/session-monitor", "/api/delivery", "/api/project", "/api/board", "/api/categories", "/api/history", "/api/history/now",
    "/api/reviewer/session", "/api/plan-topics", "/api/rounds/submit", "/api/rounds/discard", "/api/push-session"})
_LOG_PREFIXES = ("/api/comments/", "/api/plans/", "/api/copy/", "/plans/", "/__review_preview/", "/assets/")
_LOG_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"})
_LOG_ACTIONS = frozenset({"reopen", "reply", "archive", "answer-later", "accept", "restore", "push", "decision"})


def _route_label(path: str) -> str:
    if path in _LOG_ROUTES:
        return path
    for prefix in _LOG_PREFIXES:
        if path.startswith(prefix):
            action = path.rsplit("/", 1)[1]
            return prefix + "*" + (f"/{action}" if prefix == "/api/comments/" and action in _LOG_ACTIONS else "")
    return "other"


# ────────────────────────────────────────────────────────────────────────────
# Handler
# ────────────────────────────────────────────────────────────────────────────
class AnnotateHandler(http.server.BaseHTTPRequestHandler):
    _store_snapshot = None
    _store_merged = None  # (snapshot signature, cold.merge of that snapshot)
    _cold_versions = None  # (snapshot store, versions of its live cold anchors items, from the open record)
    _cold_declined = {}  # page dir -> (docs signature, item count) when a split found too little cold
    _store_responses = {}
    # shortcut: Sends that had nothing to deliver, (send_id, pushed), are known until this server stops; after that
    # _after_press alone keeps a repeat from taking later words. Upgrade: keep them in the store.
    _empty_sends = set()
    _store_builds = {}  # whole reads being built: (store signature, view, mark) -> Future, joined by the next reader
    _store_revision = None
    _item_stamps = {}  # id -> ((area, anchor, marshal bytes), _item_stamp) as of the last _store_cards
    _page_marks = {}
    _list_revision = None  # (signature, mark, revision, lists, orders) as of the last _whole_lists
    _list_marks = {}  # mark -> the revision a tab with that whole list has
    _cold_hidden = (None, frozenset())  # (generation and publications, its cards {(area, anchor, i)} of an unpublished version)
    _changed_max = 5000  # cards one view=changed answer may hold: it is written under the store lock (FLD: 850 cards, 55 ms)
    _count_rows = (None, None, {})
    _plans_listed = (None, None)
    _categories_answers = {}
    _cold_tallies = {}  # agent reader? -> (key, categories.tally of the cold generation's live items)
    _capture = None  # while /api/poll asks a read: the ETags its _respond would send
    _stamp_checked = {}
    _slow_logged = 0  # slow-request lines this process wrote
    _last_request = time.perf_counter()  # when a request last began or ended (_warm_start lets requests go first)

    def handle_one_request(self):
        from .page_names import resolution_scope
        self._started = None
        with resolution_scope():
            try:
                return super().handle_one_request()
            except ConnectionError:
                self.close_connection = True
            except Unreadable as exc:  # raised by the store load, before any response: say so, never serve less
                self.close_connection = True
                self._respond(500, json.dumps({"error": str(exc)}).encode())
            finally:
                if self._started is not None:
                    AnnotateHandler._last_request = time.perf_counter()
                    self._log_if_slow()

    # ── Slow-request log (2p1s): one line per request slower than SLOW_REQUEST_SECONDS ──
    def parse_request(self):
        from .store import lock_waited
        self._started, self._status, self._sent = time.perf_counter(), None, None  # after the request line: idle keep-alive is not counted
        AnnotateHandler._last_request = self._started
        lock_waited()
        return super().parse_request()

    def send_response(self, code, message=None):
        self._status = code
        super().send_response(code, message)

    def send_header(self, keyword, value):
        if keyword == "Content-Length":
            self._sent = value
        super().send_header(keyword, value)

    def _log_if_slow(self) -> None:
        from .store import lock_waited
        wall, waited = time.perf_counter() - self._started, lock_waited()
        if wall < SLOW_REQUEST_SECONDS:
            return
        cls = AnnotateHandler
        with _SLOW_LOG_LOCK:
            cls._slow_logged += 1
            count = cls._slow_logged
        if count > SLOW_REQUEST_LINES:
            return
        # A fixed route label and view only: paths carry preview tokens and ids, queries and bodies people's words.
        # String operations only, so a request the parser or dispatcher rejected still logs (as "other").
        path, _, query = (getattr(self, "path", None) or "").partition("?")  # unset when the request line was bad
        route = _route_label(self._strip_base(path))
        view = next((f" view={v}" for v in _STORE_VIEWS if f"view={v}" in query.split("&")), "")
        view += " (warm-up)" if getattr(self, "headers", None) is not None and self._warm_request() else ""
        method = self.command if self.command in _LOG_METHODS else "other"  # a rejected request's is any text
        line = (f"  slow {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {method} {route}{view}"
                f" {wall:.2f}s lock {waited:.2f}s status {self._status or '-'} {self._sent or '-'}B")
        if count == SLOW_REQUEST_LINES:
            line += f" (last slow line from this server: {SLOW_REQUEST_LINES} logged)"
        try:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
        except (OSError, ValueError):  # a full disk or closed log: the request it describes is already answered
            pass

    protocol_version = "HTTP/1.1"
    timeout = 15  # Bound idle keep-alive sockets, including abandoned browser connections.

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Annotate-Instance", _INSTANCE)  # verify.INSTANCE_HEADER: route proof belongs to this process
        self.send_header("X-Annotate-Now", str(int(time.time() * 1000)))  # Date has whole seconds: too coarse for "before the press"
        super().end_headers()

    # Set per-instance via make_handler():
    artifact_dir: Path
    artifact_file: str = "current.html"
    doc_id: str = ""
    slug: str = ""
    public_base_path: str = ""
    bus_dir: Path | None = None
    skill_dir: Path | None = None  # packaged web asset directory (shell.*, adapter.js)
    local_author: str | None = None
    local_author_name: str | None = None
    proxy_urls: tuple[str, ...] = ()
    trusted_access_origins: tuple[str, ...] = ()

    @staticmethod
    def _origin(value: str) -> tuple[str, str, int] | None:
        try:
            parsed = urllib.parse.urlsplit(value)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname
                    or parsed.username is not None or parsed.password is not None
                    or parsed.query or parsed.fragment or any(char.isspace() or ord(char) < 32 for char in value)):
                return None
            port = parsed.port
            if port is not None and not 0 < port < 65536:
                return None
            port = port or (443 if parsed.scheme == "https" else 80)
            return parsed.scheme, parsed.hostname.lower(), port
        except ValueError:
            return None

    def _published_proxy_origins(self) -> set[tuple[str, str, int]]:
        urls = list(self.proxy_urls)
        try:
            state = json.loads((STATE_DIR / f"{_monitor_project(self.bus_dir)}.json").read_text())
            slugs = state.get("slugs", {}) if isinstance(state, dict) else {}
            record = slugs.get(self.slug, {}) if isinstance(slugs, dict) else {}
            if not isinstance(record, dict):
                record = {}
            if (Path(record.get("slug_dir", "")).resolve() == self.artifact_dir.resolve()
                    and record.get("port") == self.server.server_address[1]
                    and record.get("transport") != "local"):
                urls.extend(record.get(field) for field in ("url", "public_url"))
        except (OSError, ValueError, TypeError):
            pass
        return {origin for value in urls if isinstance(value, str)
                and (origin := self._origin(value)) is not None and origin[0] == "https"}

    def _access_origins(self) -> set[tuple[str, str, int]]:
        values = list(self.trusted_access_origins)
        try:
            config = _projects_config()
            section = config.get(_monitor_project(self.bus_dir), {}) if isinstance(config, dict) else {}
            configured = section.get("trusted_access_origins", []) if isinstance(section, dict) else []
            if isinstance(configured, list):
                values.extend(configured)
        except (OSError, ValueError, TypeError):
            pass
        return {origin for value in values if isinstance(value, str)
                and (origin := self._origin(value)) is not None and origin[0] == "https"
                and urllib.parse.urlsplit(value).path in ("", "/")}

    def _request_origin(self) -> tuple[str, str, int] | None:
        host = self.headers.get("Host") or ""
        if any(char in host for char in ("/", "\\", "?", "#", "@")):
            return None
        direct = self._origin("http://" + host)
        if direct is not None:
            try:
                loopback = direct[1] == "localhost" or ipaddress.ip_address(direct[1]).is_loopback
            except ValueError:
                loopback = False
            legacy_agent = self.headers.get("Cf-Access-Authenticated-User-Email")
            if (loopback and direct[2] == self.server.server_address[1] and not self._has_proxy_markers()
                    and (not legacy_agent or (legacy_agent.startswith("agent:") and not self.headers.get("Origin")
                                              and not self.headers.get("Sec-Fetch-Site")))):
                return direct
        proxy = self._origin("https://" + host)
        return proxy if proxy in self._published_proxy_origins() else None

    def _allow_request(self) -> bool:
        path = urllib.parse.urlsplit(self.path).path
        if self.public_base_path and path != self.public_base_path and not path.startswith(self.public_base_path + "/"):
            self._respond(404, b'{"error":"outside published page mount"}')
            return False
        try:
            if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                raise ValueError
        except ValueError:
            self._respond(403, b'{"error":"loopback listener boundary required"}')
            return False
        origin = self._request_origin()
        supplied = self.headers.get("Origin")
        public_asset = self.command in ("GET", "HEAD") and self._is_public_inert_asset(self._strip_base(path))
        if (origin is None or (not public_asset and supplied is not None and (self._origin(supplied) != origin
                or urllib.parse.urlsplit(supplied).path not in ("", "/")))):
            self._respond(403, b'{"error":"untrusted host or origin"}')
            return False
        agent = self.headers.get("X-Annotate-Agent") or self.headers.get("Cf-Access-Authenticated-User-Email")
        if origin[0] == "http" and agent is not None and (
                supplied is not None or self.headers.get("Sec-Fetch-Site") is not None or not _AGENT_ID.fullmatch(agent)):
            self._respond(403, b'{"error":"local agent attribution requires a direct non-browser request"}')
            return False
        site = self.headers.get("Sec-Fetch-Site")
        navigation = (self.command == "GET" and self.headers.get("Sec-Fetch-Mode") == "navigate"
                      and self.headers.get("Sec-Fetch-Dest") == "document")
        if site not in (None, "none", "same-origin") and not navigation and not public_asset:
            self._respond(403, b'{"error":"cross-origin request refused"}')
            return False
        if origin[0] == "https" and not self._identity()["authenticated"]:
            route = self._strip_base(path)
            from .review_versions import preview_version
            if self.command == "GET" and preview_version(self.artifact_dir, route):
                return True  # The short-lived capability reads only this draft, never the APIs.
            bootstrap_assets = {"shell.js", "shell.css", "content.css", "daisyui.css", "quill.js", "quill.snow.css",
                                "RobotoVariable.woff2", "RobotoVariable-Italic.woff2", "app.js", "app.css", "library.js", "findings.js", "typed.js"}
            bootstrap = (self.command == "GET" and ((route == "/") or route.lstrip("/") in bootstrap_assets
                         or ((match := _ASSET_PATH_RE.fullmatch(route)) and match[2] in bootstrap_assets)))
            session = self.command == "POST" and route == "/api/reviewer/session"
            if self._asset_session_authenticated() or (self._is_funnel_origin() and (bootstrap or session)):
                return True
            self._respond(403, b'{"error":"authenticated proxy boundary required"}')
            return False
        if (self.command == "GET" and self._strip_base(path) == "/api/capabilities"
                and self._is_identity_probe()):
            return True  # Process health must not depend on page-store I/O.
        try:
            for name in ("comments.json", ".cold", "current.meta.json", "project.json", "copy.json", "rounds.ndjson", "seen.json", "read-state.json"):
                _contained_path(self.artifact_dir, name)
        except PermissionError:
            self._respond(403, b'{"error":"runtime path leaves artifact directory"}')
            return False
        return True

    # ── Path normalization ──────────────────────────────────────────
    def _strip_base(self, path: str) -> str:
        prefix = self.public_base_path
        if not prefix:
            return path
        if path == prefix:
            return "/"
        if path.startswith(prefix + "/"):
            stripped = path[len(prefix):]
            return stripped or "/"
        return path

    # Cloudflare stamps these on every request it forwards. Its connector is
    # itself a tailnet node, so a public request reaching `tailscale serve`
    # through the tunnel would otherwise carry the connector owner's login.
    _CLOUDFLARE_HEADERS = ("Cf-Ray", "Cf-Connecting-Ip", "Cf-Access-Jwt-Assertion")
    _PROXY_MARKERS = (*_CLOUDFLARE_HEADERS, "Cf-Access-Authenticated-User-Name", "Forwarded", "Via", "X-Real-IP",
                      "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Tailscale-User-Login",
                      "Tailscale-User-Name", "X-Auth-Request-User", "oai-authenticated-user-email",
                      "oai-authenticated-user-full-name", "oai-authenticated-user-full-name-encoding")

    def _has_proxy_markers(self) -> bool:
        return any(self.headers.get(name) is not None for name in self._PROXY_MARKERS)

    def _tailscale_identity(self) -> tuple[str, str]:
        """The tailnet login `tailscale serve` attaches, or ("", "").

        `tailscale serve` drops any Tailscale-User-* header a client sends and
        sets its own from the tailnet login (checked on 2026-09-23 with a
        forged header: it arrived replaced by the real login). Trust it only
        on a loopback peer (serve proxies from this host) with a *.ts.net
        Host, and never on a request Cloudflare forwarded.
        """
        login = (self.headers.get("Tailscale-User-Login") or "").strip()
        if not login:
            return "", ""
        try:
            if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                return "", ""
        except ValueError:
            return "", ""
        if any(self.headers.get(h) for h in self._CLOUDFLARE_HEADERS):
            return "", ""
        host_header = (self.headers.get("Host") or "").strip()
        try:
            hostname = urllib.parse.urlsplit("//" + host_header).hostname or ""
        except ValueError:
            return "", ""
        if (not hostname.lower().endswith(".ts.net")
                or self._origin("https://" + host_header) not in self._published_proxy_origins()):
            return "", ""
        return login, (self.headers.get("Tailscale-User-Name") or "").strip()

    def _is_direct_loopback_request(self) -> bool:
        """Accept local identity only on a direct loopback URL.

        Reverse proxies on this host can also connect from loopback, so the
        peer address alone is insufficient. Requiring a localhost/loopback
        Host keeps Cloudflare and Tailscale routes on their normal auth path.
        """
        try:
            peer_is_loopback = ipaddress.ip_address(self.client_address[0]).is_loopback
        except ValueError:
            return False
        if not peer_is_loopback or self._has_proxy_markers():
            return False

        host_header = (self.headers.get("Host") or "").strip()
        try:
            hostname = urllib.parse.urlsplit("//" + host_header).hostname
        except ValueError:
            return False
        if not hostname:
            return False
        if hostname.lower() == "localhost":
            return True
        try:
            return ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            return False

    def _identity(self) -> dict:
        """Trust recorded TailServe or an explicitly declared Access edge.

        Access JWT validation is delegated to that owner-configured edge; token
        presence here is not cryptographic verification. Local OS callers are
        attributed as agents. Browser identity uses only the local preset or
        trusted proxy, never a client-authored JSON/query/proxy claim.
        """
        email, name = self._tailscale_identity()
        if not email and self._is_funnel_origin():
            from .review_access import identity
            from .signin import member
            cookie = self.headers.get("Cookie") or ""
            email, name = member(cookie, _monitor_project(self.bus_dir))
            if not email:
                email, name = identity(self.artifact_dir, cookie)
        origin = self._origin("https://" + (self.headers.get("Host") or ""))
        if (origin in self._published_proxy_origins() and origin in self._access_origins()
                and not origin[1].endswith(".ts.net") and self.headers.get("Cf-Access-Jwt-Assertion")):
            email = (self.headers.get("Cf-Access-Authenticated-User-Email") or "").strip()
            name = (self.headers.get("Cf-Access-Authenticated-User-Name") or "").strip()
        if self._is_direct_loopback_request() and not self.headers.get("Origin") and not self.headers.get("Sec-Fetch-Site"):
            agent = self.headers.get("X-Annotate-Agent") or self.headers.get("Cf-Access-Authenticated-User-Email") or ""
            if _AGENT_ID.fullmatch(agent):
                email, name = agent, ""
        if not email and self.local_author and self._is_direct_loopback_request():
            email = self.local_author
            name = self.local_author_name or name
        return {
            "email": email or None,
            "name": name or None,
            "authenticated": bool(email) and not email.startswith("agent:"),
        }

    def _agent_reader(self) -> bool:
        return str(self._identity()["email"] or "").startswith("agent:") or (
            self._is_direct_loopback_request() and not self.local_author
            and not self.headers.get("Origin") and not self.headers.get("Sec-Fetch-Site"))

    def _author(self, parsed=None) -> str:
        return self._identity()["email"] or "anonymous"

    def _warm_request(self) -> bool:
        """uzd: this process's own warm-up asks; its token never leaves this process."""
        token = self.headers.get("X-Annotate-Warm") or ""
        return self._is_direct_loopback_request() and hmac.compare_digest(token.encode(), _WARM_TOKEN.encode())

    def _warm_author(self) -> str | None:
        """uzd: the reader whose categories the warm-up rebuilds."""
        return (self.headers.get("X-Annotate-Warm-Author") or None) if self._warm_request() else None

    def _is_funnel_origin(self) -> bool:
        origin = self._origin("https://" + (self.headers.get("Host") or ""))
        if origin not in self._published_proxy_origins():
            return False
        try:
            state = json.loads((STATE_DIR / f"{_monitor_project(self.bus_dir)}.json").read_text())
            record = state.get("slugs", {}).get(self.slug, {})
            return (record.get("transport") == "funnel" and record.get("port") == self.server.server_address[1]
                    and Path(record.get("slug_dir", "")).resolve() == self.artifact_dir.resolve())
        except (OSError, ValueError, TypeError):
            return False

    def _reviewer_session(self):
        from .review_access import asset_cookie_name, cookie_name, issue_cookie
        try:
            length = int(self.headers.get("Content-Length") or "0")
            if not 0 < length <= 4096 or not self._is_funnel_origin():
                raise ValueError("invalid reviewer session request")
            payload = json.loads(self.rfile.read(length))
            cookie = issue_cookie(self.artifact_dir, payload.get("key"), payload.get("name", "Reviewer"), self.headers.get("Cookie") or "")
        except (OSError, ValueError, TypeError, AttributeError):
            return self._respond(403, b'{"error":"invalid review link"}')
        path = (self.public_base_path or "") + "/"
        self._respond(200, b'{"ok":true}', cache_control="no-store", extra_headers={
            "Set-Cookie": [
                f"{cookie_name(self.artifact_dir)}={cookie}; Path={path}; Max-Age=2592000; HttpOnly; Secure; SameSite=Strict",
                f"{asset_cookie_name(self.artifact_dir)}={cookie}; Path={path}assets/; Max-Age=2592000; HttpOnly; Secure; SameSite=None",
            ]})

    def _asset_session_authenticated(self) -> bool:
        """The scoped cookie permits only opaque image/video loads, never CORS."""
        from .review_access import identity
        path = self._strip_base(urllib.parse.urlsplit(self.path).path)
        if (self.command not in ("GET", "HEAD") or not self._is_public_inert_asset(path)
                or self.headers.get("Sec-Fetch-Mode") not in (None, "no-cors") or not self._is_funnel_origin()):
            return False
        from .signin import member
        cookie = self.headers.get("Cookie") or ""
        return bool(identity(self.artifact_dir, cookie, asset=True)[0]
                    or member(cookie, _monitor_project(self.bus_dir), asset=True)[0])

    def _signin_route(self) -> bool:
        """Google sign-in lives outside every page mount, at signin.ROUTE on the Funnel host."""
        from . import signin
        parsed = urllib.parse.urlsplit(self.path)
        if (parsed.path not in (signin.ROUTE + "/login", signin.ROUTE + "/callback", signin.ROUTE + "/denied",
                                signin.ROUTE + "/about", signin.ROUTE + "/privacy", signin.ROUTE + "/terms")
                or not signin.configured() or self._strip_base(parsed.path) != parsed.path):
            return False
        try:
            loopback = ipaddress.ip_address(self.client_address[0]).is_loopback
        except ValueError:
            loopback = False
        if not loopback or not self._is_funnel_origin():
            self._respond(404, b'{"error":"sign-in is served only on the Funnel host"}')
            return True
        origin = self._origin("https://" + (self.headers.get("Host") or ""))
        code, headers, body = signin.handle(parsed.path, parsed.query, self.headers.get("Cookie") or "",
                                            "https://" + origin[1] + ("" if origin[2] == 443 else f":{origin[2]}"))
        self._respond(code, body, "text/html; charset=utf-8", cache_control="no-store", extra_headers=headers)
        return True

    def _signin_gate(self) -> str:
        """Where a Funnel visitor with no access goes once the shell has checked for a #review= key."""
        from . import signin
        if not signin.configured() or not self._is_funnel_origin() or self._identity()["authenticated"]:
            return ""
        signed_in = signin.session(self.headers.get("Cookie") or "")[0]
        return signin.ROUTE + ("/denied" if signed_in else "/login") + "?next="

    # ── Consolidated pages ───────────────────────────────────────────
    # `annotate consolidate` leaves consolidated.json in a page it merged
    # into another page. The page then takes no writes, its address goes to
    # the matching tab of the new page, and ?archived=1 shows it read-only.
    def _moved(self) -> dict | None:
        from .consolidate import marker
        return marker(self.artifact_dir)

    def _moved_to(self, moved: dict) -> str | None:
        """The new page's address, for this request's origin."""
        target = moved.get("target") if isinstance(moved.get("target"), dict) else {}
        project, slug = target.get("project"), target.get("slug")
        name = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z")
        if not (isinstance(project, str) and isinstance(slug, str) and name.fullmatch(project) and name.fullmatch(slug)):
            return None
        try:
            record = json.loads((STATE_DIR / f"{project}.json").read_text(encoding="utf-8"))["slugs"][slug]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        from .urls import mounted_url
        origin = self._request_origin()
        fields = ("public_url", "url") if origin and origin[0] == "https" else ("local_url",)
        url = next((record[f] for f in fields if isinstance(record.get(f), str) and record[f]), None)
        url = mounted_url(url, record.get("public_base_path"))
        if not url or not url.lower().startswith(("http://", "https://")):
            return None
        return url.split("#", 1)[0].split("?", 1)[0]

    def _redirect_moved(self, parsed, route_path: str) -> bool:
        moved = self._moved()
        if not moved or moved.get("archived") or route_path not in ("/", ""):
            return False
        if "archived" in urllib.parse.parse_qs(parsed.query, keep_blank_values=True):
            return False
        from .consolidate import tab_fragment
        url = self._moved_to(moved)
        if not url:
            target = moved.get("target") if isinstance(moved.get("target"), dict) else {}
            self._respond(503, f"This page moved to {target.get('project')}/{target.get('slug')}, "
                          "which is not published yet.".encode(), "text/plain; charset=utf-8", cache_control="no-store")
            return True
        self._respond(302, b"", cache_control="no-store",
                      extra_headers={"Location": url + "#" + tab_fragment(moved, parsed.query)})
        return True

    def _refuse_moved_write(self, route_path: str, *, respond=None) -> bool:
        # A reviewer session only issues a cookie, which the read-only view needs. History's question changes nothing.
        if route_path in ("/api/reviewer/session", "/api/history/now"):
            return False
        moved = self._moved()
        if not moved:
            return False
        target = moved.get("target") if isinstance(moved.get("target"), dict) else {}
        body = {"error": ("this page is archived; it is read-only" if moved.get("archived") else
                          f"this page moved to {target.get('project')}/{target.get('slug')}; it is read-only"),
                "moved_to": self._moved_to(moved)}
        (respond or self._respond)(410, json.dumps(body).encode(), cache_control="no-store")
        return True

    # ── GET ──────────────────────────────────────────────────────────
    def _poll_read(self, route_path, parsed) -> bool:
        """The reads a tab's poll repeats, each answered with an ETag (see _respond); False for any other route."""
        if route_path == "/api/read-state":
            self._v2_get_read_state(parsed)
        elif route_path == "/api/session-monitor":
            self._v2_get_session_monitor(parsed)
        elif route_path == "/api/delivery":
            from .delivery import delivery_status
            self._respond(200, json.dumps(delivery_status(_monitor_project(self.bus_dir), self.slug)).encode(), "application/json")
        elif route_path == "/api/project":
            try:
                body = json.dumps(self._project_payload()).encode()
            except (OSError, ValueError) as exc:
                self._respond(500, json.dumps({"error": str(exc)}).encode(), "application/json")
            else:
                self._respond(200, body, "application/json", cache_control="no-store")
        elif route_path == "/api/board":
            from .board import board_status
            from .project_state import load_project
            try:
                status = board_status(load_project(self.artifact_dir).get("board"))
            except (OSError, ValueError) as exc:
                self._respond(500, json.dumps({"error": str(exc)}).encode(), "application/json")
            else:
                self._respond(200, json.dumps(status).encode(), "application/json", cache_control="no-store", conditional=True)
        elif route_path == "/api/categories":
            self._get_categories()
        elif route_path.startswith("/api/plans/"):
            from .categories import plan_meta
            try:
                with _locked_store(self.artifact_dir, write=False):
                    meta = plan_meta(self.artifact_dir, urllib.parse.unquote(route_path[len("/api/plans/"):]),
                                     store=self._v2_load(read_only=True))
                body = json.dumps(meta).encode()
            except KeyError:
                self._respond(404, b'{"error":"plan not found"}')
            except (ValueError, OSError) as exc:
                self._respond(400, json.dumps({"error": str(exc)}).encode())
            else:
                self._respond(200, body, cache_control="no-store", conditional=True)
        elif route_path == "/api/history":
            self._v2_get_history(parsed)
        elif route_path == "/comments.json":
            self._v2_get_store(parsed)
        elif route_path == "/current.meta.json":
            self._v2_get_meta()
        else:
            return False
        return True

    _POLL_READS = 12  # more than a tab's poll makes (7 on FLD)

    def _v2_get_poll(self, parsed):
        """A tab's whole poll in one request (uzd.10). `u` lists the reads its last poll made, as the
        page names them (./comments.json?view=page); the answer is the ETag each would have now,
        every file's stamp taken once for all of them. Unchanged, it is a 304 like any poll read,
        and the page re-reads only the ones whose ETag moved."""
        urls = urllib.parse.parse_qs(parsed.query).get("u", [])[:self._POLL_READS]
        path, etags = self.path, {}
        try:
            with _stamps_once():
                for url in urls:
                    self._capture = []
                    self.path = (self.public_base_path or "") + "/" + url.removeprefix("./")
                    inner = urllib.parse.urlparse(self.path)
                    route = self._strip_base(inner.path)
                    if url.startswith("./") and "/." not in inner.path and self._poll_read(route, inner):
                        etags[url] = (self._capture or [None])[0]
                    else:
                        etags[url] = None
        finally:
            self.path, self._capture = path, None
        self._respond(200, json.dumps({"etags": etags}).encode(), extra_headers={"Vary": "X-Annotate-Store-Mark"})

    def do_GET(self):
        if not self._warm_request():
            return self._do_get()
        from .store import warming
        with warming(self.artifact_dir) as release:
            if release:
                respond = self._respond

                def released(*args, **kwargs):  # the store work is done: a publish never waits for the response
                    release()
                    return respond(*args, **kwargs)
                self._respond = released
                try:
                    return self._do_get()
                finally:
                    del self._respond  # a kept-alive connection's next request answers as usual
        # A publish holds the page folder: this read would take the store lock its next step needs.
        self._respond(423, b"")

    def _do_get(self):
        self._promote_ids = ()  # a kept-alive connection's last write must not reach this request
        if self._signin_route() or not self._allow_request():
            return
        parsed = urllib.parse.urlparse(self.path)
        if self.public_base_path and parsed.path == self.public_base_path:
            # Relative shell assets and API URLs require a directory base.
            location = self.public_base_path + "/"
            if parsed.query:
                location += "?" + parsed.query
            self._respond(308, b"", extra_headers={"Location": location})
            return
        route_path = self._strip_base(parsed.path)
        if route_path == "/api/capabilities":
            return self._v2_get_capabilities(parsed)
        if self._redirect_moved(parsed, route_path):
            return

        if route_path == "/api/poll":
            return self._v2_get_poll(parsed)
        if self._poll_read(route_path, parsed):
            return
        if route_path == "/api/comments":
            return self._v2_get_comments(parsed)
        if route_path == "/api/saved":  # asked before a save or a Send is repeated: an older release answers 404, and nothing is repeated
            send = {"send_id": urllib.parse.parse_qs(parsed.query).get("id", [""])[0]}
            authors = self._reviewer_authors(self._author(parsed))
            return self._respond(200, json.dumps({"repeats": True, "sent": self._sent_already(send, authors, False) or self._sent_already(send, authors, True)}).encode(), cache_control="no-store")
        if route_path == "/api/seen":
            return self._v2_get_seen(parsed)
        if route_path == "/api/identity":
            return self._v2_get_identity(parsed)
        if route_path == "/api/share-link":
            return self._v2_get_share_link()
        if route_path == "/api/copy":
            from .copy_state import load_copy
            try:
                copy = load_copy(self.artifact_dir)
                body = json.dumps(copy_view(copy) if self._agent_reader() else copy, ensure_ascii=False).encode()
            except (OSError, ValueError) as exc:
                return self._respond(500, json.dumps({"error": str(exc)}).encode())
            return self._respond(200, body, cache_control="no-store")
        if route_path.startswith("/plans/"):
            match = re.fullmatch(r"/plans/([^/]+)/(v[0-9]{1,10})\.html", urllib.parse.unquote(route_path))
            if not match:
                return self._respond(400, b'{"error":"invalid plan path"}')
            return self._v2_serve_content(parsed, plan_id=match[1], plan_version=match[2])
        if route_path.lstrip("/") in _WEB_ASSETS:
            return self._serve_skill_asset(route_path.lstrip("/"))
        # A distinct path survives CDN configurations that strip query strings.
        m = _ASSET_PATH_RE.match(route_path)
        if m:
            return self._serve_versioned_asset(m.group(2), m.group(1))
        if route_path.startswith("/__review_preview/"):
            from .review_versions import preview_version
            with _locked_store(self.artifact_dir, write=False):
                version = preview_version(self.artifact_dir, route_path)
                if version:
                    body = _version_file(self.artifact_dir, version).read_bytes()
            if version:
                return self._respond(200, body, "text/html; charset=utf-8", cache_control=_NO_STORE)
            return self._respond(404, b"Not found")
        if route_path == "/content":
            return self._v2_serve_content(parsed)
        if route_path == "/" or route_path == "":
            with _locked_store(self.artifact_dir, write=False):
                response = self._v2_root_response(parsed)
            return self._respond(*response)
        return self._serve_static(route_path)

    # ── POST ─────────────────────────────────────────────────────────
    def do_POST(self):
        if not self._allow_request():
            return
        parsed = urllib.parse.urlparse(self.path)
        route_path = self._strip_base(parsed.path)
        if self._refuse_moved_write(route_path):
            return
        self._promote_ids = self._route_ids(route_path, self.command)

        if route_path == "/api/reviewer/session":
            return self._reviewer_session()
        if route_path.startswith("/api/copy/"):
            match = re.fullmatch(r"/api/copy/([^/]+)/(proposal|revisions|restore|approve)", route_path)
            if match:
                return self._post_copy_proposal(urllib.parse.unquote(match[1]), restore=match[2] == "restore",
                                                approve=match[2] == "approve")
        if route_path.startswith("/api/comments/") and route_path.endswith("/reopen"):
            cid = urllib.parse.unquote(route_path[len("/api/comments/"):-len("/reopen")])
            return self._post_finding_reopen(cid)
        if route_path == "/api/comments":
            return self._v2_post_comments(parsed)
        if route_path == "/api/plan-topics":
            return self._post_plan_topics()
        if route_path == "/api/comments/batch":
            return self._v2_post_comments_batch(parsed)
        if route_path == "/api/rounds/submit":
            return self._v2_post_rounds_submit(parsed)
        if route_path == "/api/rounds/discard":
            return self._v2_post_rounds_discard(parsed)
        if route_path == "/api/history/now":
            return self._post_history_now(parsed)
        if route_path == "/api/push-session":
            return self._v2_post_push_session(parsed)
        if route_path == "/api/seen":
            return self._v2_post_seen(parsed)
        if route_path == "/api/read-state":
            return self._v2_post_read_state(parsed)
        if route_path.startswith("/api/comments/") and route_path.endswith("/reply"):
            cid = route_path[len("/api/comments/"):-len("/reply")]
            return self._v2_post_reply(cid, parsed)
        if route_path.startswith("/api/comments/") and route_path.endswith("/archive"):
            cid = route_path[len("/api/comments/"):-len("/archive")]
            return self._v2_post_archive(cid, parsed)
        if route_path.startswith("/api/comments/") and route_path.endswith("/answer-later"):
            cid = route_path[len("/api/comments/"):-len("/answer-later")]
            return self._v2_post_answer_later(cid, parsed)
        if route_path.startswith("/api/comments/") and route_path.endswith("/accept"):
            cid = route_path[len("/api/comments/"):-len("/accept")]
            return self._v2_post_accept(cid, parsed)
        if route_path.startswith("/api/comments/") and route_path.endswith("/restore"):
            cid = route_path[len("/api/comments/"):-len("/restore")]
            return self._v2_post_restore(cid, parsed)
        if route_path.startswith("/api/comments/") and route_path.endswith("/push"):
            cid = route_path[len("/api/comments/"):-len("/push")]
            return self._v2_post_push_single(cid, parsed)
        if route_path.startswith("/api/comments/") and route_path.endswith("/decision"):
            cid = route_path[len("/api/comments/"):-len("/decision")]
            return self._v2_post_decision(cid, parsed)
        self._respond(404, b'{"error":"Not found"}')
        return

    def do_PUT(self):
        if not self._allow_request():
            return
        parsed = urllib.parse.urlparse(self.path)
        route_path = self._strip_base(parsed.path)
        if self._refuse_moved_write(route_path):
            return
        self._promote_ids = self._route_ids(route_path, self.command)
        if route_path.startswith("/api/comments/") and "/replies/" in route_path:
            return self._v2_reply_note(route_path, "PUT")
        if route_path.startswith("/api/comments/"):
            cid = route_path[len("/api/comments/"):]
            return self._v2_put_comment(cid, parsed)
        self._respond(404, b'{"error":"Not found"}')

    def do_DELETE(self):
        if not self._allow_request():
            return
        parsed = urllib.parse.urlparse(self.path)
        route_path = self._strip_base(parsed.path)
        if self._refuse_moved_write(route_path):
            return
        self._promote_ids = self._route_ids(route_path, self.command)
        if route_path.startswith("/api/comments/") and "/replies/" in route_path:
            return self._v2_reply_note(route_path, "DELETE")
        if route_path.startswith("/api/comments/"):
            return self._v2_delete_comment(route_path[len("/api/comments/"):])
        self._respond(404, b'{"error":"Not found"}')

    def _v2_reply_note(self, route_path: str, method: str):
        """A reviewer's note on a card (one of their replies), by position:
        PUT edits it and it goes with the next Send; DELETE removes it while it
        is unsent. `ts` must match, so a shifted list never hits another note."""
        cid, _, rest = route_path[len("/api/comments/"):].partition("/replies/")
        try:
            index = int(rest)
        except ValueError:
            return self._respond(404, b'{"error":"Not found"}')
        payload = {}
        if method == "PUT":
            payload, err = self._read_json_body()
            if err:
                return
            if not isinstance(payload, dict):
                return self._respond(400, b'{"error":"expected object"}')
        ts = payload.get("ts") or urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("ts", [None])[0]
        author = self._identity()["email"] or "anonymous"
        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            c = next((c for items in store["anchors"].values() for c in items if c.get("id") == cid), None)
            replies = (c or {}).get("replies") or []
            if c is None or not 0 <= index < len(replies) or replies[index].get("ts") != ts:
                return self._respond(404, b'{"error":"note not found"}')
            reply = replies[index]
            if reply.get("author") != author:
                return self._respond(403, b'{"error":"only your own notes can be changed"}')
            typed = _typed(payload, author)
            if _holds(reply, typed, author):
                return self._respond(200, json.dumps({**c, "ok": True}, ensure_ascii=False).encode())
            if _overtaken(payload, [reply.get("text")]):
                return self._respond(409, json.dumps({"error": "the note was changed somewhere else", "card": c}, ensure_ascii=False).encode())
            if why := _finished_since(payload, store, c, self._version_order()):
                return self._respond(409, json.dumps({"error": why, "card": c, "finished": True}, ensure_ascii=False).encode())
            remember(c, author)
            answers = reply is _answering_reply(c)
            if method == "PUT":
                text = str(payload.get("text") or "").strip()
                if not text:
                    return self._respond(400, b'{"error":"text required"}')
                reply["text"] = text
                reply["edited_at"] = _now_iso()
                reply["sent_at"] = None  # the edit goes with the next Send
                reply.pop("discarded_at", None)  # also words he takes up again
                if typed:
                    reply["typed"] = [*_ids_of(reply), *typed]
                if answers:
                    c["decision"]["text"] = text
            else:
                if not _note_unsent(c, reply):
                    return self._respond(409, b'{"error":"a sent note is edited, not deleted"}')
                _bury(c, replies.pop(index))
                if answers:
                    _take_answer_back(c)
            self._v2_save(store)
        _bus_append(self.bus_dir, self.slug, {"event": "comment_reply_edited" if method == "PUT" else "comment_reply_deleted",
                                              "comment_id": cid, "reply_ts": ts, "author": author, **self._session_fields()})
        self._respond(200, json.dumps({**c, "ok": True}, ensure_ascii=False).encode())

    def _v2_delete_comment(self, comment_id: str):
        """A reviewer deletes their own comment before it is sent. Anything the
        agent has seen through a Send, or answered, is archived instead."""
        author = self._identity()["email"] or "anonymous"
        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            found = next(((aid, c) for aid, items in store["anchors"].items() for c in items
                          if c.get("id") == comment_id), None)
            if not found:
                return self._respond(404, b'{"error":"not found"}')
            anchor_id, c = found
            if c.get("author") != author:
                return self._respond(403, b'{"error":"only your own comments can be deleted"}')
            # `flagged_at`: it went out once, also when an edit or Re-open has taken the sent mark off since.
            if (c.get("flagged_for_session") or c.get("flagged_at") or c.get("replies") or c.get("response_text") or c.get("decision_request")
                    or c.get("decision") or c.get("round_pending")):
                return self._respond(409, b'{"error":"sent or answered comments are archived, not deleted"}')
            store["anchors"][anchor_id].remove(c)
            if not store["anchors"][anchor_id]:
                del store["anchors"][anchor_id]
            _bury(store, c)
            self._v2_save(store)
        _bus_append(self.bus_dir, self.slug, {"event": "comment_deleted", "comment_id": comment_id,
                                              "anchor_id": anchor_id, "author": author, **self._session_fields()})
        self._respond(200, json.dumps({"deleted": comment_id}).encode())

    def do_OPTIONS(self):
        if not self._allow_request():
            return
        self._respond(204, b"", extra_headers={"Allow": "GET, HEAD, POST, PUT, DELETE, OPTIONS"})

    def do_HEAD(self):
        self.do_GET()

    # ── v2.19: agent session attribution ─────────────────────────────
    def _session_fields(self) -> dict:
        """{"session_id": ...} when the caller sent X-Annotate-Session, else {}.
        Spread into every bus event a request emits so agent-authored events
        can be attributed to the session that produced them. Browsers never
        send the header, so reviewer events are unaffected."""
        sid = (self.headers.get("X-Annotate-Session") or "").strip()
        return {"session_id": sid} if sid else {}

    def _read_json_body(self):
        """Parse the request body as JSON. Returns (payload, None) or
        (None, error_bytes) after having ALREADY responded 400."""
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(body) if body else {}, None
        except json.JSONDecodeError as exc:
            self._respond(400, json.dumps({"error": f"invalid json: {exc}"}).encode())
            return None, b"bad"

    @staticmethod
    def _version_guard():
        if VERSION_GUARD_PAGE is None:
            return None
        from .version_guard import cached_server_status
        return cached_server_status(*VERSION_GUARD_PAGE)

    def _is_identity_probe(self):
        return (self.headers.get("X-Annotate-Identity") == "1" and self._is_direct_loopback_request()
                and not self.headers.get("Origin") and not self.headers.get("Sec-Fetch-Site"))

    def _v2_get_capabilities(self, parsed):
        from . import __version__
        identity = {
            "version": __version__,
            "runtime": RUNTIME_MANIFEST,
        }
        if self._is_identity_probe():
            identity.update(pid=os.getpid(), slug_dir=str(self.artifact_dir), port=self.server.server_address[1],
                            public_base_path=self.public_base_path)
            return self._respond(200, json.dumps(identity).encode(), "application/json", cache_control="no-store")
        self._respond(200, json.dumps({
            **identity,
            "version_guard": None if self._moved() else self._version_guard(),
            "archive": True,
            "held": True,  # em5q: rounds and pushes leave out the cards a Send holds back (`held`)
            "receipt_ids": True,  # em5q H4: Send summary lines may name their card (`id`); held cards' lines are dropped
            "read_only": self._moved() is not None,
            "automatic_round_delivery": True,
            "private_share_links": self._is_funnel_origin(),
            "copy_blocks": True,
            # This server honors consolidated.json: no writes, redirect home.
            "consolidation": True,
            "batch": True,
            "review_ready": True,
            "rounds": True,
            "decision_schema": 2,
            "decision_request_cap": _DECISION_REQUEST_CAP,
            # D2: the verdicts a current chrome should OFFER. A chrome that
            # does not find "changes" here renders the pre-D2 "Comment"
            # button; the server still accepts that verdict either way.
            "verdicts": list(self._DECISION_VERDICTS_OFFERED),
        }).encode(), "application/json")

    # ── V2 routes ────────────────────────────────────────────────────
    def _store_path(self) -> Path:
        return self.artifact_dir / "comments.json"

    def _meta_path(self) -> Path:
        return self.artifact_dir / "current.meta.json"

    def _store_signature(self):
        from .cold import stamp
        # The cold generations' stat too (cold.py): a damaged generation never hides behind a warm cache.
        try:
            stat = self._store_path().stat()
            hot = (str(self._store_path()), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        except FileNotFoundError:
            hot = (str(self._store_path()),)
        return hot + (stamp(self.artifact_dir),)

    _promote_ids = ()  # this request's target ids (see _route_ids)

    @staticmethod
    def _route_ids(route_path: str, method: str) -> tuple:
        """The item a write route targets, raw and unquoted (handlers use either)."""
        if not route_path.startswith("/api/comments/") or (method, route_path) == ("POST", "/api/comments/batch"):
            return ()
        cid = route_path[len("/api/comments/"):].split("/", 1)[0]
        return tuple({cid, urllib.parse.unquote(cid)}) if cid else ()

    def _v2_load(self, *, read_only=False, merged=False) -> dict:
        """comments.json as a cold.Hot: what writes and the page view use. `merged`: the whole
        store (cold items too, cold.merge), read-only, for readers that show or count everything.

        A writer's load (not read_only) owns the snapshot; the item its route targets, if cold,
        is moved back here, so promotion persists only with that transaction's save."""
        from .cold import Hot, attach, merge, promote_id
        cls = type(self)
        with _locked_store(self.artifact_dir, write=False):
            signature = self._store_signature()
            snapshot = cls._store_snapshot
            if snapshot is None or snapshot[0] != signature:
                # Unreadable (not missing) raises for readers too: a 500 caches nothing, so no empty
                # projection or ETag outlives the fault, and the next request reads again.
                for _ in range(3):  # a restore replacing files mid-read (no lock holds it off): read again
                    store = attach(self.artifact_dir, _load_v2_store(self._store_path()), lazy=True)
                    _join_reply_answers(store)
                    before, signature = signature, self._store_signature()
                    if signature == before:
                        break
                snapshot = (before, store)  # still changing: the next request reads again
                cls._store_snapshot = snapshot
            elif not isinstance(snapshot[1], Hot):
                # A save's bytes (_write_hot), parsed now: no object its handler still reads.
                body, index = snapshot[1]
                snapshot = (snapshot[0], Hot(json.loads(body), index=index))
                cls._store_snapshot = snapshot
            if merged:
                if cls._store_merged is None or cls._store_merged[0] != snapshot[0]:
                    cls._store_merged = (snapshot[0], merge(snapshot[1]))
                return cls._store_merged[1]
            if not read_only:
                # Transfer ownership to this locked transaction. An aborted
                # write leaves no mutated cache: the next reader reloads disk.
                # A durable save returns the same snapshot to the cache.
                cls._store_snapshot = None
                # Read caches over this snapshot share its objects: none outlives a writer's edits.
                cls._store_merged = None
                cls._store_responses.clear()
                for cid in self._promote_ids:
                    promote_id(snapshot[1], cid)
            return snapshot[1]

    def _cold_docs(self, store, meta=None) -> dict:
        """The documents the page view shows (see _page_store) for this store."""
        return {**_review_docs(self.artifact_dir, self._read_meta() if meta is None else meta),
                **_plan_docs(self.artifact_dir, store)}

    def _v2_save(self, store: dict) -> None:
        from .cold import KEY, attach, settle
        store = attach(self.artifact_dir, store)
        if KEY in store:
            settle(store, *_rules_for(self._cold_docs(store)))
        self._write_hot(store)

    def _write_hot(self, store: dict) -> None:
        from .store import write_hot_store
        body = write_hot_store(self._store_path(), store)
        # The cache keeps the bytes, never this writer's objects: its handler reads them after the lock
        # (receipt, bus event) while the next writer would own and change them.
        type(self)._store_snapshot = (self._store_signature(), (body, getattr(store, "index", None)))
        type(self)._store_responses.clear()

    def _split_due(self, store, sig) -> bool:
        """Does comments.json need a new split for the page view's documents (`sig`)?"""
        from . import cold
        from .cold import KEY, MIN_ITEMS, count_items
        if not cold.SPLIT:
            return False  # 2.34.0: a split page is kept as it is, a whole one stays whole
        if KEY in store:
            return store[KEY].get("docs") != sig
        count = count_items(store)
        declined = type(self)._cold_declined.get(str(self.artifact_dir))
        # A page found too small stays one file until it grows or its documents change.
        return count >= MIN_ITEMS and not (declined and declined[0] == sig and count < declined[1] + MIN_ITEMS)

    def _split_store(self) -> None:
        """Split settled feedback from older versions off into a cold generation (cold.py)."""
        from .cold import KEY, count_items, rebalance
        from .review_versions import visible_store
        with _locked_store(self.artifact_dir):
            meta = self._read_meta()
            store = self._v2_load(read_only=True)
            docs = self._cold_docs(store, meta)
            rules, sig = _rules_for(docs)
            if not self._split_due(store, sig):
                return
            hot = rebalance(self.artifact_dir, store, rules,
                            lambda whole: _page_keep(visible_store(self.artifact_dir, whole, meta), docs, rules),
                            sig, self._write_hot)
            if KEY not in hot:
                type(self)._cold_declined[str(self.artifact_dir)] = (sig, count_items(hot))

    def _store_cards(self, signature, store: dict, cold=None) -> tuple:
        """(mark, revision, {id: (stamp, revision changed)}) for this store revision.
        `cold`: the cold.Hot `store` was projected from; its live cold items count too."""
        from .cold import live_keys
        from .store import _mark
        cls = type(self)
        last = cls._store_revision
        if last is None or last[0] != signature:
            previous = last[3] if last else {}
            revision = last[2] + 1 if last else 0
            mark = hashlib.blake2s(repr(signature).encode(), digest_size=12).hexdigest()
            cards = {}
            # An item whose exact content (its marshal bytes) and place are unchanged keeps its stamp.
            stamped, cls._item_stamps = cls._item_stamps, {}

            def note(cid, stamp):
                old = previous.get(cid)
                cards[cid] = old if old and old[0] == stamp else (stamp, revision)

            for area in ("anchors", "archived"):
                for anchor, items in store[area].items():
                    for c in items:
                        if "id" in c:
                            key = (area, anchor, _mark(c))
                            hit = stamped.get(c["id"])
                            stamp = hit[1] if hit and key[2] is not None and hit[0] == key else _item_stamp(area, anchor, c)
                            cls._item_stamps[c["id"]] = (key, stamp)
                            note(c["id"], stamp)
            for key in live_keys(cold) if cold is not None else ():
                note(cold.index.brief(*key)["id"], cold.index.stamp(*key))
            cls._store_revision = (signature, mark, revision, cards)
        return cls._store_revision[1:]

    def _since_fields(self, since: str, marks: tuple) -> dict:
        """What changed after the tab's mark `since`."""
        mark, _, cards = marks
        if not since or since == mark:
            return {}
        base = type(self)._page_marks.get(since)
        # An expired mark cannot distinguish history from new activity.
        if base is None:
            return {"snapshot_expired": True}
        changed = [cid for cid, (_, changed_at) in cards.items() if changed_at > base]
        return {"changed_after": changed} if changed else {}

    def _store_base(self, agent, meta, signature, *, split=True):
        """The page view before any tab's mark: (store, marks or None); None when it first
        needs a new cold split (cold.py) and `split` allows one."""
        from .cold import KEY, live_keys, ordered, phantoms
        from .review_versions import visible_store
        hot = self._v2_load(read_only=True)
        docs = self._cold_docs(hot, meta)
        sig = _docs_sig(docs)
        if split and not agent and self._split_due(hot, sig):
            return None
        # Cold items are what this view leaves out, so it reads comments.json alone.
        fast = not agent and KEY in hot and hot.index is not None and hot[KEY].get("docs") == sig
        store = visible_store(self.artifact_dir, ordered(hot) if fast else self._v2_load(read_only=True, merged=True), meta)
        if agent:
            store = store_view(store)
        marks = None
        # Carry provenance remains on disk and in full comments.json;
        # the shell does not render it. Decision history is rendered.
        store = {**store, "current_version": meta.get("current"), **{area: {anchor: [{k: v for k, v in comment.items() if k != "carry_history"}
                                            for comment in items]
                                   for anchor, items in store.get(area, {}).items()}
                             for area in ("anchors", "archived")}}
        if not agent:
            marks = self._store_cards(signature, store, hot if fast else None)
            store["store_mark"] = marks[0]
            cls = type(self)
            cls._page_marks[marks[0]] = marks[1]
            if len(cls._page_marks) > 4096:
                del cls._page_marks[next(iter(cls._page_marks))]
        # Label migration must not look like a content change to the shell.
        numbers = _pin_item_numbers(store, phantoms(hot) if fast else None)
        rows = ()
        if fast:
            index = hot.index

            def by_place():  # {area: {anchor: [row or None per item]}}: JSON, for the open record
                derived = index.derived(sig, _page_rules(docs))["rows"]
                return {area: {aid: [derived.get((area, aid, i)) for i in range(len(items))]
                               for aid, items in index.lists[area].items()} for area in ("anchors", "archived")}
            placed = index.memo("rows", sig, by_place)
            rows = [row for area, aid, i in live_keys(hot) if (row := placed[area][aid][i])]
        store = _page_store(store, numbers, docs, rows)
        return store, marks

    def _whole_snapshot(self, meta, signature, since, view, agent) -> tuple:
        """Under the store lock, what a whole read is built from later without it: the file's bytes, the cold index
        (never changed) and what changed since the tab's mark. The cached store's own objects belong to the next writer."""
        fields = {}
        if view == "poll" and not agent:
            _, _, marks = self._whole_lists(meta, signature)
            fields = {**self._since_fields(since, marks), "store_mark": marks[0]}
        index = self._v2_load(read_only=True).index  # first: it refuses an unreadable file
        path = self._store_path()
        return path.read_bytes() if path.exists() else None, index, fields

    def _whole_lists(self, meta, signature) -> tuple:
        """The whole list as its readers get it, with the archive's cards left as their index: (the store,
        {(area, anchor): its cards in order}, the marks of _store_cards). Notes which lists changed in this revision."""
        from .cold import AREAS, KEY, _keys, _merge_list, ordered, phantoms
        from .review_versions import visible_store
        cls = type(self)
        hot = self._v2_load(read_only=True)
        split = KEY in hot and hot.index is not None
        store, copies = visible_store(self.artifact_dir, ordered(hot) if split else hot, meta), {}
        store = {**store, "current_version": meta.get("current"), **{area: {aid: [
            copies.setdefault(id(c), {k: v for k, v in c.items() if k != "carry_history"}) for c in items]
            for aid, items in store.get(area, {}).items()} for area in AREAS}}
        marks = self._store_cards(signature, store, hot if split else None)
        # Label migration must not look like a content change to the shell.
        _pin_item_numbers(store, phantoms(hot) if split else None)
        lists, at = {}, split and (hot.index.gen, hot.index.digest, signature[1:])
        if split and cls._cold_hidden[0] != at:
            cold = hot.index.lists
            shown = {id(c) for area in visible_store(self.artifact_dir, cold, meta).values() for items in area.values() for c in items}
            cls._cold_hidden = at, frozenset((area, aid, i) for area in AREAS for aid, items in cold[area].items()
                                             for i, c in enumerate(items) if id(c) not in shown)
        hidden = cls._cold_hidden[1] if split else ()
        for area in AREAS:
            for aid in _keys(hot, area) if split else store[area]:
                items = (hot.get(area) or {}).get(aid) or []
                tokens = hot[KEY]["lists"][area].get(aid) if split else None
                lists[area, aid] = [c if isinstance(c, int) else copies[id(c)] for c in (
                    _merge_list(tokens, None, items, take=int) if tokens else items)
                    if ((area, aid, c) not in hidden if isinstance(c, int) else id(c) in copies)]
        last = cls._list_revision
        if last is None or last[0] != signature:
            revision, previous, orders = last[2] + 1 if last else 0, last[3] if last else {}, last[4] if last else {}

            def shows(area, aid, c):  # not the card's stamp alone: that leaves out the number and the agent's saved view
                if isinstance(c, int):
                    return hot.index.stamp(area, aid, c), hot.index.brief(area, aid, c).get("number")
                return hashlib.blake2b(json.dumps(c).encode(), digest_size=12).digest()
            now = {}
            for (area, aid), items in lists.items():
                key, old = tuple(shows(area, aid, c) for c in items), previous.get((area, aid))
                now[area, aid] = old if old and old[0] == key else (key, revision)
            order = {area: tuple(aid for at, aid in lists if at == area) for area in AREAS}
            orders = {area: orders[area] if area in orders and orders[area][0] == order[area] else (order[area], revision) for area in AREAS}
            cls._list_revision = (signature, marks[0], revision, now, orders)
        cls._list_marks[marks[0]] = cls._list_revision[2]
        if len(cls._list_marks) > 4096:
            del cls._list_marks[next(iter(cls._list_marks))]
        return store, lists, marks

    def _changed_since(self, meta, signature, since) -> bytes | None:
        """view=changed: every anchor list that differs from the whole list a tab got with the mark `since`, whole and in
        order, and the order of the anchors when that differs. None: the tab needs the whole list."""
        cls = type(self)
        base = cls._list_marks.get(since)  # now: this revision's own mark may push the oldest one out
        if base is None:
            return None
        last = cls._list_revision
        if last[0] == signature and last[1] == since:
            return json.dumps({"changed_from": since, "store_mark": since}).encode()
        store, lists, _ = self._whole_lists(meta, signature)
        _, mark, _, now, orders = cls._list_revision
        places = [place for place in lists if now[place][1] > base]
        if sum(len(lists[place]) for place in places) > cls._changed_max:
            return None
        index = self._v2_load(read_only=True).index
        out = {k: v for k, v in store.items() if k != "approved_plans"}  # the server's own: the browser never reads it (FLD: 75 KB)
        out.update(anchors={}, archived={}, changed_from=since, store_mark=mark,
                   order={area: aids for area, (aids, changed) in orders.items() if changed > base})
        for area, aid in places:
            out[area][aid] = [{k: v for k, v in index.lists[area][aid][c].items() if k != "carry_history"} if isinstance(c, int) else c
                              for c in lists[area, aid]]
        return json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode()

    def _build_whole(self, snapshot, view, agent, meta, compressed) -> tuple:
        """The whole store for one reader, from a _whole_snapshot. Holds no lock: saves and Sends go on meanwhile."""
        from .cold import Hot, merge
        from .review_versions import visible_store
        body, index, fields = snapshot
        own = _validate_store(json.loads(body)) if body is not None else {"schema_version": 2, "anchors": {}, "archived": {}}
        store = visible_store(self.artifact_dir, merge(Hot(own, index=index)), meta)
        if agent:
            store = store_view(store)
        if view == "poll":
            # Carry provenance remains on disk and in full comments.json;
            # the shell does not render it. Decision history is rendered.
            store = {**store, "current_version": meta.get("current"),
                     **{area: {aid: [{k: v for k, v in c.items() if k != "carry_history"} for c in items]
                               for aid, items in store.get(area, {}).items()} for area in ("anchors", "archived")}}
            # Label migration must not look like a content change to the shell.
            _pin_item_numbers(store)
            store = {**store, **fields}
        body = _store_json(store)
        packed = gzip.compress(body, compresslevel=6, mtime=0) if compressed else body
        return (packed, compressed) if len(packed) < len(body) else (body, False)

    def _with_cards(self, store: dict, also: tuple, meta: dict) -> dict:
        """#40118: the page view plus the cards `also` names, which it left out: the reviewer's typed text sits on them.
        "t:<id>" names the card that has the typed text with that id."""
        from .cold import AREAS, live_id
        from .review_versions import visible_store
        hot = self._v2_load(read_only=True)
        shown = {c.get("id") for area in AREAS for items in store[area].values() for c in items}
        want, typed = set(also) - shown, {name[2:] for name in also if name.startswith("t:")}
        found = {area: {} for area in AREAS}
        for area in AREAS:
            for aid, items in (hot.get(area) or {}).items():
                for c in items:
                    if c.get("id") in want or typed and c.get("id") not in shown and any(t["id"] in typed for x in _texts(c) for t in _ids_of(x)):
                        want.discard(c["id"])
                        found[area].setdefault(aid, []).append(c)
        for area, aid, i in filter(None, (live_id(hot, cid) for cid in sorted(want))):
            found[area].setdefault(aid, []).append(hot.index.lists[area][aid][i])
        found = visible_store(self.artifact_dir, found, meta)
        rules, _ = _rules_for(self._cold_docs(hot, meta))
        numbers = self._whole_numbers(meta)
        out = {**store, "omitted": {doc: dict(left) for doc, left in store["omitted"].items()}, "numbers": dict(store["numbers"])}
        for area in AREAS:
            out[area] = dict(store[area])
            for aid, items in found[area].items():
                out[area][aid] = [*out[area].get(aid, ()), *({k: v for k, v in c.items() if k != "carry_history"} for c in items)]
                for c in items:
                    _count_omitted(out["omitted"], rules, area, c, -1)
                    if c["id"] in numbers:
                        out["numbers"].setdefault(c["id"], numbers[c["id"]])
        return out

    _old_numbers = (None, {})  # see _whole_numbers

    def _whole_store(self, meta) -> dict:
        """The cards the reviewer gets in the whole list: no card of an unpublished version. Read only, not to be kept."""
        from .review_versions import visible_store
        return visible_store(self.artifact_dir, self._v2_load(read_only=True, merged=True), meta)

    def _whole_numbers(self, meta) -> dict:
        """{id: label} as the whole list gives them (a reissued #12 reads 12·2), worked out once per state of the page."""
        from .cli import _item_numbers
        versions = tuple(h.get("version") for h in meta.get("history") or [] if isinstance(h, dict))
        drafts = None if versions or meta.get("current") else sorted(p.name for p in (self.artifact_dir / ".review-drafts").glob("v*.json"))
        state, cls = (self._store_signature(), meta.get("current"), versions, drafts), type(self)
        if cls._old_numbers[0] != state:
            cls._old_numbers = state, _item_numbers(self._whole_store(meta), meta.get("current"))
        return cls._old_numbers[1]

    def _get_old_cards(self, query: dict) -> None:
        """view=old: the next 50 older cards of a document, newest first (old_cards.py)."""
        from .old_cards import LISTS, old_cards
        doc, version, listing, search, *places = ((query.get(k) or [""])[0] for k in ("doc", "v", "list", "q", "after", "until"))
        try:
            places = [json.loads(p) if p else None for p in places]
            after, until = ((str(p[0]), int(p[1]), str(p[2])) if p else None for p in places)
        except (ValueError, TypeError, IndexError, KeyError):
            return self._respond(400, b'{"error":"after or until is not a place in the list"}')
        with _locked_store(self.artifact_dir, write=False):
            hot, meta = self._v2_load(read_only=True), self._read_meta()
        if hot.index is not None:
            hot.index.lists  # noqa: B018  parsed once, before the lock (see _v2_get_store)
        with _locked_store(self.artifact_dir, write=False):
            hot, meta = self._v2_load(read_only=True), self._read_meta()
            docs = self._cold_docs(hot, meta)
            if doc not in docs or listing not in LISTS:
                return self._respond(404, b'{"error":"no such list"}')
            answer = old_cards(self._whole_store(meta), docs, _rules_for(docs)[0], doc, version, listing, search[:200], after, until=until)
            numbers = self._whole_numbers(meta)
            answer["numbers"] = {cid: numbers[cid] for cid in answer["ids"] if cid in numbers}
            body = json.dumps(answer, ensure_ascii=False, separators=(",", ":")).encode()
        self._respond(200, body, conditional=True, extra_headers={"X-Annotate-View": "old"})

    def _post_history_now(self, parsed) -> None:
        """{asks: [...]} -> {answers: [...]}: History as it stands, of the review and of a plan, all from one snapshot
        (history_answer.py); null for a plan that is gone, {error} for one that cannot be read. A read: it comes as a POST because
        a question names a mark for each listed version, and those can be too many for an address."""
        from .categories import plan_meta
        from .delivery import delivery_status
        from .history_answer import history_answer, snapshot
        from .paths import BUS_ARCHIVE_ROOT
        from .review_history import review_history
        body, bad = self._read_json_body()
        if bad:
            return None
        asks = body.get("asks") if isinstance(body, dict) else None

        def sound(ask):
            return (isinstance(ask, dict) and re.fullmatch(r"review|plan:[a-z0-9-]{1,64}", str(ask.get("doc"))) and isinstance(ask.get("tabs"), list)
                    and type(ask.get("rows")) is int)
        if not (isinstance(asks, list) and 1 <= len(asks) <= 4 and all(map(sound, asks))):
            return self._respond(400, b'{"error":"asks: 1 to 4, each with doc (review or plan:<id>), tabs and rows"}')
        authors, kept = self._reviewer_authors(self._author(parsed)), type(self)._history_now
        bus = self.bus_dir / f"{self.slug}.ndjson" if self.bus_dir else None
        asked = [json.dumps([*(ask.get(k) for k in ("doc", "tabs", "viewed", "rows")), sorted(authors)]) for ask in asks]
        plans = [self.artifact_dir / "plans" / ask["doc"][5:] / "meta.json" for ask in asks if ask["doc"] != "review"]

        def state():
            sent = delivery_status(_monitor_project(self.bus_dir), self.slug).get("deliveries") or ()
            return self._history_signature(bus, *plans), {d["id"]: d["delivered"] for d in sent}

        with _locked_store(self.artifact_dir, write=False):
            # Every tab with History open asks this again and again: while no file changed, no card is read for it.
            now = state()
            if all(ask.get("mark") and kept.get(key) == (*now, ask["mark"]) for ask, key in zip(asks, asked)):
                return self._respond(200, json.dumps({"answers": [{"mark": ask["mark"], "same": True} for ask in asks]}).encode(), cache_control="no-store")
            hot = self._v2_load(read_only=True)
        if hot.index is not None:
            hot.index.lists  # noqa: B018  parsed once, before the lock (see _v2_get_store)
        try:
            with type(self)._history_response_lock, _locked_store(self.artifact_dir, write=False):
                meta = self._read_meta()
                rounds = review_history(self.artifact_dir, bus, BUS_ARCHIVE_ROOT, bus_cache=type(self)._history_bus_cache, sends_only=True)["rounds"]
                store, (files, delivered) = self._whole_store(meta), state()
                cards, numbers = [(area, anchor, c) for area in ("anchors", "archived") for anchor, items in store[area].items() for c in items], self._whole_numbers(meta)
                answers = []
                for ask, key in zip(asks, asked):
                    kept.pop(key, None)
                    try:
                        try:
                            mine = meta if ask["doc"] == "review" else plan_meta(self.artifact_dir, ask["doc"][5:], store=self._v2_load(read_only=True))
                        except KeyError:
                            answers.append(None)
                            continue
                        answers.append(history_answer(snapshot(
                            doc=ask["doc"], versions=[h for h in mine.get("history") or [] if isinstance(h, dict)], stamps=meta.get("content_stamps") or {} if mine is meta else {},
                            cards=cards, numbers=numbers, rounds=rounds, delivered=delivered,
                            reader=authors, unsent=lambda c: _comment_needs_push(c, authors)), ask))
                        kept[key] = files, delivered, answers[-1]["mark"]
                    except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:  # one broken plan does not take the review down
                        answers.append({"error": f"could not be read: {exc}"})
                while len(kept) > 32:
                    del kept[next(iter(kept))]
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
            return self._respond(500, json.dumps({"error": f"History could not be read: {exc}"}).encode())
        return self._respond(200, json.dumps({"answers": answers}, ensure_ascii=False, separators=(",", ":")).encode(), cache_control="no-store")

    @contextmanager
    def _store_response(self):
        """Prepare one early response and write it only after the store transaction exits successfully."""
        response = None

        def defer(*args, **kwargs):
            nonlocal response
            response = args, kwargs

        with _locked_store(self.artifact_dir):
            yield defer
        if response is not None:
            args, kwargs = response
            self._respond(*args, **kwargs)

    def _v2_get_store(self, parsed=None):
        view = (urllib.parse.parse_qs(parsed.query).get("view") or [None])[0] if parsed else None
        poll = view in ("poll", "page", "changed")
        agent = self._agent_reader()
        if view == "old" and not agent:
            return self._get_old_cards(urllib.parse.parse_qs(parsed.query))
        since = self.headers.get("X-Annotate-Store-Mark", "") if poll and not agent else ""
        named = (urllib.parse.parse_qs(parsed.query).get("also") or [""])[0] if view == "page" and not agent else ""
        also = tuple(sorted({cid for cid in named.split(",") if cid})[:200])
        compressed = _accepts_gzip(self.headers.get("Accept-Encoding", ""))
        job = None
        if also or view in ("poll", "changed"):  # #40118: the archive these cards are in is parsed once (FLD 0.45 s), before the lock; it never changes
            with _locked_store(self.artifact_dir, write=False):
                index = self._v2_load(read_only=True).index
            if index is not None:
                index.lists  # noqa: B018
        for attempt in range(2):
            with _locked_store(self.artifact_dir, write=False):
                meta = self._read_meta()
                current_version = meta.get("current")
                try:
                    draft_stamp = (self.artifact_dir / ".review-drafts").stat().st_mtime_ns
                except FileNotFoundError:
                    draft_stamp = None
                published = tuple(h.get("version") for h in meta.get("history") or [] if isinstance(h, dict))
                signature = (self._store_signature(), current_version, published, draft_stamp)
                projection = None
                if view == "page":
                    try:  # The projected store includes question anchors from the current body.
                        body_stamp = _version_file(self.artifact_dir, current_version).stat().st_mtime_ns
                    except (OSError, ValueError):
                        body_stamp = None
                    projection = (body_stamp, _plan_stamps(self.artifact_dir))
                cache = type(self)._store_responses
                if cache.get("signature") != signature:
                    cache.clear()
                    cache["signature"] = signature
                if view == "changed":
                    asked, cached = (since, compressed), cache.get(view)
                    if cached is not None and cached[0] == asked:
                        representation = cached[1]
                        break
                    body = self._changed_since(meta, signature, since) if since else None
                    if body is not None:
                        packed = gzip.compress(body, compresslevel=6, mtime=0) if compressed else body
                        representation = (packed, compressed) if len(packed) < len(body) else (body, False)
                        if since != type(self)._list_revision[1]:  # one answer is kept: a poll asks for its ETag, then reads it
                            cache[view] = asked, representation
                        break
                    view, since = "poll", ""  # a mark from before a restart, or too much to compare: the whole list
                # Keep one marked variant per view and encoding, even when tabs sent different marks.
                key = (view if poll else None, compressed, agent)
                if since:
                    key += ("marked",)
                variant = (signature, projection, since, also)  # with the signature: an entry kept after a save never matches
                cached = cache.get(key)
                if cached is not None and cached[0] == variant:
                    representation = cached[1]
                    break
                if view != "page":
                    # #40118: the whole list takes seconds to build. Only its snapshot is taken here; a reader
                    # that asks for the same list meanwhile waits for that build instead of starting another.
                    job = (signature, key, since)
                    build = type(self)._store_builds.get(job)
                    mine = build is None
                    if mine:
                        snapshot = self._whole_snapshot(meta, signature, since, view, agent)
                        build = type(self)._store_builds[job] = Future()
                    break
                # A tab's new mark alone reuses the projected page store (uzd.9).
                base = cache.get(("page", agent))
                if base is None or base[0] != projection:
                    built = self._store_base(agent, meta, signature, split=attempt == 0)
                    base = None if built is None else (projection, built)
                    if base is not None:
                        cache["page", agent] = base
                if base is not None:
                    store, marks = base[1]
                    if since:
                        store = {**store, **self._since_fields(since, marks or self._store_cards(signature, store))}
                    if also:
                        store = self._with_cards(store, also, meta)
                    body = json.dumps(store, ensure_ascii=False, separators=(",", ":")).encode()
                    packed = gzip.compress(body, compresslevel=6, mtime=0) if compressed else body
                    representation = (packed, compressed) if len(packed) < len(body) else (body, False)
                    cache[key] = (variant, representation)
                    break
            try:
                self._split_store()
            except (OSError, ValueError) as exc:  # every step left a whole store; serve it unsplit
                print(f"  cold split failed: {exc}", flush=True)
        if job:
            if mine:
                try:
                    build.set_result(self._build_whole(snapshot, view, agent, meta, compressed))
                    if cache.get("signature") == signature:  # else a save has made it old: not worth its memory
                        cache[key] = (variant, build.result())
                except BaseException as exc:
                    build.set_exception(exc)
                    raise
                finally:
                    del type(self)._store_builds[job]
            representation = build.result()
        self._respond(200, b"", "application/json", conditional=True, representation=representation,
                      extra_headers={"Vary": "X-Annotate-Store-Mark"} if poll else None)

    def _v2_get_meta(self):
        with _locked_store(self.artifact_dir, write=False):
            representation = self._v2_meta_representation(
                urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("view") == ["page"])
        self._respond(200, b"", representation=representation)

    def _v2_meta_representation(self, short=False):
        """`short` (?view=page), on a page with more versions than History lists at first: of each only its name, and
        what the page needs without History (#40128). `history_mark` and `stamps_mark` stand for the whole list and its
        content stamps, in both answers."""
        from .delivery import delivery_status
        from .workspace import owner_data

        p = self._meta_path()
        try:
            source = p.read_bytes()
        except FileNotFoundError:
            source = None
        except OSError:
            source = b""
        # mmap writes can leave even nanosecond mtime/ctime unchanged. Hash the
        # exact bytes parsed so stat races and same-size edits cannot hide changes.
        signature = hashlib.sha256(source).digest() if source is not None else None
        try:
            project = self._project_payload()
        except (OSError, ValueError):
            project = {"name": page_name(self.artifact_dir), "modules": []}
        injected = {"name": project["name"], "project_info": project,
                    "delivery_status": delivery_status(_monitor_project(self.bus_dir), self.slug)}
        owner = owner_data(self._registered_record() or {})
        compressed = _accepts_gzip(self.headers.get("Accept-Encoding", ""))
        key = (signature, json.dumps((injected, owner), sort_keys=True), compressed, short)
        # Two encodings for each of at most two injected/auth contexts. Never
        # cache a validator alone: injection changes must change the actual body.
        with type(self)._meta_response_lock:
            cache = type(self)._meta_responses
            representation = cache.get(key)
            if representation is None:
                try:
                    snapshot = type(self)._meta_snapshot
                    if snapshot is None or snapshot[0] != signature:
                        try:
                            raw = json.loads(source) if source is not None else {"current": "v1", "history": []}
                        except (OSError, ValueError):
                            raw = {}  # Keep the live summaries, as _read_meta() does.
                        if not isinstance(raw, dict):
                            raw = {}
                        snapshot = (signature, raw)
                        type(self)._meta_snapshot = snapshot
                        cache.clear()
                    meta = {**snapshot[1], **injected}
                    if owner:
                        meta["owner"] = owner
                    if isinstance(meta.get("owner"), dict):
                        target = meta["owner"].get("target") or {}
                        meta["owner"] = dict(meta["owner"])
                        if isinstance(target.get("terminal_name"), str):
                            meta["owner"]["terminal_name"] = target["terminal_name"]
                        meta["owner"] = {k: v for k, v in meta["owner"].items() if k != "target"}
                    history = meta.get("history")
                    if isinstance(history, list) and len(history) > 20 and all(isinstance(h, dict) for h in history):
                        for name, value in (("history_mark", history), ("stamps_mark", meta.get("content_stamps"))):
                            meta[name] = hashlib.sha256(json.dumps(value).encode()).hexdigest()[:16]
                        if short:
                            meta.pop("content_stamps", None)
                            meta["history_short"] = True
                            latest = meta.get("current") or history[-1].get("version")
                            meta["history"] = [h if h.get("version") == latest else
                                               {k: h[k] for k in ("version", "fixes") if k in h} for h in history]
                    data = json.dumps(meta).encode()
                except (OSError, ValueError):
                    data = b"{}"
                packed = gzip.compress(data, compresslevel=6, mtime=0) if compressed else data
                representation = (packed, True) if len(packed) < len(data) else (data, False)
                if len(cache) >= 4:
                    del cache[next(iter(cache))]
                cache[key] = representation
        return representation

    def _v2_get_history(self, parsed):
        try:
            with type(self)._history_response_lock:
                representation = self._v2_history_representation(parsed)
        except (OSError, ValueError) as exc:
            return self._respond(500, json.dumps({"error": str(exc)}).encode())
        if representation is None:
            return self._respond(503, b'{"error":"history changed during reconstruction; retry"}')
        return self._respond(200, b"", "application/json", representation=representation)

    def _history_signature(self, bus, *more) -> tuple:
        """The state on disk of all that History is made from, and of the files `more`."""
        from .cold import stamp
        from .paths import BUS_ARCHIVE_ROOT
        from .review_history import history_buses
        from .store import backend
        signature = []
        for path in (self._store_path(), self._meta_path(), self.artifact_dir / "rounds.ndjson", *history_buses(bus, BUS_ARCHIVE_ROOT), *more):
            try:
                stat = path.stat()
                signature.append((str(path), stat.st_dev, stat.st_ino, stat.st_size,
                                  stat.st_mtime_ns, stat.st_ctime_ns))
            except FileNotFoundError:
                signature.append((str(path),))
        # SQLite indexes the bus. The read transaction can update its WAL even when History inputs are unchanged.
        return backend(self.artifact_dir) if bus is not None else None, signature, stamp(self.artifact_dir)

    def _v2_history_representation(self, parsed):
        from .paths import BUS_ARCHIVE_ROOT
        from .review_history import review_history

        bus = self.bus_dir / f"{self.slug}.ndjson" if self.bus_dir else None
        compressed = _accepts_gzip(self.headers.get("Accept-Encoding", ""))
        latest = urllib.parse.parse_qs(parsed.query).get("latest") == ["1"]

        def disk_signature():
            return self._history_signature(bus, *(() if latest else (self.artifact_dir / kind for kind in ("versions", "content"))))

        responses = type(self)._history_responses
        cache = responses.get(latest, {})
        for _ in range(3):
            # Check even cache hits under the transaction lock, so a
            # reader waiting on a writer cannot return its old revision.
            with _locked_store(self.artifact_dir, write=False):
                signature = disk_signature()
                if cache.get("signature") == signature:
                    break
                meta_bytes = store_bytes = None
                if not latest:
                    meta_bytes = self._meta_path().read_bytes()
                    store_bytes = self._store_path().read_bytes() if self._store_path().exists() else b"{}"
            try:
                history = review_history(self.artifact_dir, bus, BUS_ARCHIVE_ROOT,
                                         meta_bytes=meta_bytes, store_bytes=store_bytes,
                                         bus_cache=type(self)._history_bus_cache, latest=latest)
            except (OSError, ValueError):
                with _locked_store(self.artifact_dir, write=False):
                    if disk_signature() != signature:
                        continue
                raise
            # Reconstruction stays outside the writer lock, but every
            # input must belong to the revision copied above.
            with _locked_store(self.artifact_dir, write=False):
                if disk_signature() != signature:
                    continue
            cache = responses[latest] = {"signature": signature, "body": json.dumps(history, ensure_ascii=False).encode()}
            break
        else:
            return None
        if compressed not in cache:
            body = cache["body"]
            packed = gzip.compress(body, compresslevel=6, mtime=0) if compressed else body
            cache[compressed] = (packed, True) if len(packed) < len(body) else (body, False)
        return cache[compressed]

    def _v2_get_comments(self, parsed):
        params = urllib.parse.parse_qs(parsed.query)
        flt_status = (params.get("status") or [None])[0]
        flt_version = (params.get("version") or [None])[0]
        with _locked_store(self.artifact_dir, write=False):
            from .review_versions import visible_store
            store = visible_store(self.artifact_dir, self._v2_load(read_only=True, merged=True), self._read_meta())
            if self._agent_reader():
                store = store_view(store)
        out = []
        for anchor_id, items in store.get("anchors", {}).items():
            for c in items:
                if flt_status and c.get("status") != flt_status:
                    continue
                if flt_version and c.get("version") != flt_version:
                    continue
                out.append(c)
        self._respond(200, json.dumps(out, ensure_ascii=False).encode(), "application/json")

    def _has_content_dir(self) -> bool:
        return (self.artifact_dir / "content").is_dir()

    def _version_path(self, version: str | None):
        if version:
            from .review_versions import draft_path, shown
            if draft_path(self.artifact_dir, version).exists() and not shown(self._read_meta(), version):
                raise FileNotFoundError('review version is not ready')
        if version:
            return _version_file(self.artifact_dir, version)
        return _contained_path(self.artifact_dir, "current.html")

    def _extractable_version(self, version: str | None) -> bool:
        """True when a baked legacy version can be served through the shell.

        Chrome baked into versions/<v>.html at generation time is why a fix to
        the artifact chrome never reached an already-published page. When the
        canvas sentinels are present the server can recover the author's
        content and serve it through the universal shell instead, so chrome
        comes from the skill dir on every request like it does for every other
        slug. Nothing is written to disk — see _v2_serve_content.
        """
        try:
            target = self._version_path(version)
            if not target.exists() or not target.is_file():
                return False
            return has_canvas_sentinels(target.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            return False

    def _shell_eligible(self, parsed=None) -> bool:
        if self._has_content_dir():
            return True
        version = None
        if parsed is not None:
            params = urllib.parse.parse_qs(parsed.query)
            version = (params.get("v") or [None])[0]
        if version is None:
            version = self._read_meta().get("current")
        return self._extractable_version(version)

    def _v2_root_response(self, parsed):
        v = (urllib.parse.parse_qs(parsed.query).get("v") or [None])[0]
        if not v and not self._read_meta().get("current") and (self.artifact_dir / ".review-drafts").exists():
            return 503, b'{"error":"no Review version is ready"}'
        try:
            target = self._version_path(v)
        except FileNotFoundError:
            return 404, b'{"error":"review version is not ready"}'
        except ValueError:
            return 400, b'{"error":"invalid version"}'
        except PermissionError:
            return 403, b'{"error":"forbidden version path"}'
        # Universal-shell slugs serve the shared shell.html at root; the shell
        # reads ?v= client-side and loads the right iframe src. A slug earns
        # that path either by having a content/ dir of chrome-free docs, or by
        # being a baked legacy artifact the server can extract on the fly.
        # Anything else (no sentinels, e.g. hand-written HTML that never went
        # through template.html) still gets the old direct-serve behavior.
        if self._shell_eligible(parsed) or self._is_funnel_origin():
            shell_path = (self.skill_dir / "shell.html") if self.skill_dir else None
            if shell_path and shell_path.exists():
                try:
                    html = shell_path.read_text(encoding="utf-8")
                except OSError:
                    return 500, b"Read error"
                # PATH-versioned chrome asset refs: new file mtime -> new URL
                # PATH -> guaranteed edge cache miss. (?v= query stamps proved
                # insufficient: some CDN configs strip query strings from the
                # cache key, so the stamped URL still hit the stale entry.)
                base = self.public_base_path or ""
                for name in _WEB_ASSETS:
                    if not (self.skill_dir / name).is_file():
                        continue
                    for attribute in ("href", "src"):
                        html = html.replace(f'{attribute}="{name}"',
                            f'{attribute}="{base}/assets/{_mtime_stamp(self.skill_dir / name)}/{name}"')
                if gate := self._signin_gate():
                    html = html.replace("</head>", f'<meta name="annotate-signin" content="{gate}">\n</head>', 1)
                return 200, html.encode("utf-8"), "text/html; charset=utf-8", _NO_STORE
            # skill_dir/shell.html missing — fail loudly rather than silently
            # falling back, so a broken deploy is visible instead of masked.
            return 500, b'{"error":"shell.html not found next to sync_server.py"}'

        if not target.exists() or not target.is_file():
            return 404, b"Not found"
        try:
            data = target.read_bytes()
        except OSError:
            return 500, b"Read error"
        return 200, data, "text/html; charset=utf-8"

    def _ensure_content_stamp(self, version: str, html: str, content_path: Path) -> None:
        """Persist the displayed version's content stamp when its input changes."""
        key = (str(self.artifact_dir), version)
        cache = type(self)._stamp_checked
        meta_path = self._meta_path()
        # Mapped writes can change bytes without changing any stat field.
        try:
            checked = (_file_key(content_path), _file_key(meta_path), html, meta_path.read_bytes())
        except OSError:
            checked = None
        if checked is not None and cache.get(key) == checked:
            return
        with _locked_store(self.artifact_dir):  # reuse the store lock; meta writes are rare & small
            meta = self._read_meta()
            existing = (meta.get("content_stamps") or {}).get(version)
            computed = compute_content_stamps(html)
            computed["_mtime"] = content_path.stat().st_mtime
            if existing and all(existing.get(field) == value for field, value in computed.items()):
                if checked is not None:
                    if key not in cache and len(cache) >= 4:
                        del cache[next(iter(cache))]
                    cache[key] = checked
                return
            try:
                self._merge_content_stamp(version, computed)
            except OSError:
                pass

    def _merge_content_stamp(self, version: str, computed: dict) -> None:
        """Persist one content stamp without clobbering a concurrent writer.

        current.meta.json is not owned by this server: the CLI rewrites it too
        (`publish-version` swaps `current`). Reading the whole document,
        mutating it, and writing it back would race that — a request that read
        the meta before a version swap would write back the OLD `current`,
        silently reverting the page and making it appear to change on every
        reload. Re-read and write inside an exclusive file lock, and touch only
        our own key, so nothing this server does can revert someone else's
        edit. The window still needs the CLI to take the same lock to close
        completely; this removes the long read-to-write gap that made it easy
        to hit.
        """
        from .store import update_meta

        def mutate(fresh):
            stamps = fresh.setdefault("content_stamps", {})
            for old in stamps.values():  # drop the unread per-section hashes older pages carry
                if isinstance(old, dict):
                    old.pop("sections", None)
            stamps[version] = computed

        update_meta(self.artifact_dir, mutate, read=self._read_meta, durable=True)

    def _v2_serve_content(self, parsed, *, plan_id=None, plan_version=None):
        # Keep version selection and content reads atomic. A slow client must
        # only hold up its own socket once the response is ready.
        with _locked_store(self.artifact_dir, write=False) if plan_id is None else nullcontext():
            response = self._v2_content_response(parsed, plan_id=plan_id, plan_version=plan_version)
        return self._respond(*response)

    def _v2_content_response(self, parsed, *, plan_id, plan_version):
        """GET /content?v=vN — serve the chrome-free extracted content doc
        for version vN, with adapter.js injected before </body>. Falls back
        to 'current' version from current.meta.json when ?v= is omitted.
        """
        params = urllib.parse.parse_qs(parsed.query)
        v = plan_version or (params.get("v") or [None])[0]
        if not v:
            meta = self._read_meta()
            v = meta.get("current")
        if not v:
            return 400, b'{"error":"no version specified and no current.meta.json"}'
        try:
            if plan_id is None:
                from .review_versions import draft_path, shown
                if draft_path(self.artifact_dir, v).exists() and not shown(self._read_meta(), v):
                    return 404, b'{"error":"review version is not ready"}'
            if plan_id is not None:
                from .categories import plan_meta, safe_path, validate_plan_id
                validate_plan_id(plan_id)
                meta = plan_meta(self.artifact_dir, plan_id)
                if v not in {item.get("version") for item in meta.get("history", [])}:
                    return 404, b'{"error":"plan version not found"}'
                entry = next(item for item in meta.get("history", []) if item.get("version") == v)
                if meta.get("managed") and not entry.get("legacy"):
                    from .approval_catalog import render_plan
                    html = render_plan(self.artifact_dir, meta, v)
                    target = None
                else:
                    target = safe_path(self.artifact_dir, f"plans/{plan_id}/versions/{v}.html")
            else:
                target = _version_file(self.artifact_dir, v, "content")
        except ValueError:
            return 400, b'{"error":"invalid version"}'
        except KeyError:
            return 404, b'{"error":"plan not found"}'
        except PermissionError:
            return 403, b'{"error":"forbidden content path"}'
        if target is None:
            pass  # Approval-managed Plans render immutable evidence, not manual files.
        elif target.exists() and target.is_file():
            try:
                html = target.read_text(encoding="utf-8")
            except OSError:
                return 500, b"Read error"
            if plan_id is None:
                self._ensure_content_stamp(v, html, target)
            elif has_canvas_sentinels(html):
                # A Markdown plan is stored in the old page template, whose
                # light-only canvas colours left dark-theme text unreadable.
                # Serve its canvas as a content document, like Review.
                try:
                    html = build_content_document(html, title=page_name(self.artifact_dir))
                except ExtractionError:
                    pass
        else:
            if plan_id is not None:
                return 404, b'{"error":"plan content not found"}'
            # No content/ doc: recover one from the baked legacy artifact.
            # Doing this at request time rather than as a one-off migration is
            # what keeps chrome fixes universal — a legacy page picks up the
            # current adapter.js on its next request exactly like a migrated
            # slug, with no file to re-generate and no stale duplicate on
            # disk. An explicit content/<v>.html always wins, so a hand-tuned
            # extraction is never overridden.
            try:
                baked = self._version_path(v)
            except PermissionError:
                return 403, b'{"error":"forbidden version path"}'
            if not baked.exists() or not baked.is_file():
                return 404, f'{{"error":"content not found for version {v}"}}'.encode()
            try:
                raw = baked.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return 500, b"Read error"
            try:
                html = _content_document(raw, title=page_name(self.artifact_dir)) if has_canvas_sentinels(raw) else raw
            except ExtractionError as exc:
                return 500, json.dumps({"error": f"could not extract content for {v}: {exc}"}).encode()
            self._ensure_content_stamp(v, html, baked)

        # Inject adapter.js (served from /adapter.js, which _strip_base +
        # do_GET route to the skill dir) plus a small bootstrap so the
        # adapter knows which version/base-path it's running under.
        # Both injected refs carry content hashes for immutable caching.
        base = self.public_base_path or ""
        evidence_tokens = {}
        if plan_id is None and not self._moved():
            from .approval_catalog import seal_review
            from .cold import live_keys, ordered
            with _locked_store(self.artifact_dir, write=False):
                hot, cls = self._v2_load(read_only=True), type(self)
                # Cards are anchors items on version v: when the open record shows no cold one, the hot
                # store yields the same cards and the archive stays unparsed.
                cached = cls._cold_versions
                if cached is None or cached[0] is not hot:
                    briefs = [hot.index.brief(*key) for key in live_keys(hot) if key[0] == "anchors"]
                    cached = cls._cold_versions = (hot, {b.get("version") for b in briefs if isinstance(b.get("version"), str)})
                store = self._v2_load(read_only=True, merged=True) if v in cached[1] else ordered(hot)
                html, evidence_tokens = seal_review(self.artifact_dir, html, v, store, base)
        if plan_id is not None:
            # A plan version has the same page-local asset root as Review.
            html = re.sub(r"<base\b[^>]*>", "", html, flags=re.IGNORECASE)
            html = _insert_in_head(html, f'<base href="{base}/">')
        css = f'<link rel="stylesheet" href="{base}/assets/{_mtime_stamp((self.skill_dir or WEB_DIR) / "daisyui.css")}/daisyui.css">'
        # The copy of content.css a page carries for standalone viewing; the
        # linked current file must win over it. Every document gets
        # content.css: annotate owns colour, type and width (adapter.js
        # ownAuthorStyles gives hand-built documents the .aa typography).
        html = re.sub(r'<style data-annotate-style="managed">.*?</style>|<style>\s*\.aa\{.*?</style>', '', html,
                      count=1, flags=re.DOTALL)
        css += f'<link rel="stylesheet" href="{base}/assets/{_mtime_stamp((self.skill_dir or WEB_DIR) / "content.css")}/content.css">'
        html = html.replace('</head>', css + '</head>', 1) if '</head>' in html else _insert_in_head(html, css)
        adapter_v = _mtime_stamp((self.skill_dir / "adapter.js") if self.skill_dir else None)
        implicit_asks = []
        if plan_id is None:
            from .pagegen import PageGenError
            try:
                source = _contained_path(self.artifact_dir, f"source/{v}.md")
                implicit_asks = _implicit_asks(source.read_text(encoding="utf-8"))
            except (OSError, ValueError, PageGenError):
                pass  # Missing or invalid source cannot safely distinguish an explicit section citation.
        content_meta = json.dumps({"version": v, "publicBasePath": base, "slug": self.slug,
                                   "evidence": evidence_tokens,
                                   "implicitAsks": implicit_asks,
                                   **({"doc": "plan:" + plan_id, "category": "plans"} if plan_id else {})}).replace("<", "\\u003c")
        bootstrap = (
            f'<script>window.__ANNOTATE_CONTENT_META__='
            f'{content_meta};</script>\n'
            f'<script src="{base}/assets/{adapter_v}/adapter.js"></script>\n'
        )
        if "</body>" in html:
            html = html.replace("</body>", bootstrap + "</body>", 1)
        else:
            html = html + bootstrap

        # Resolve the relative diagram-plot.js ref (src="../diagram-plot.js"
        # from the old versions/ layout). It is served by
        # _serve_versioned_asset, which prefers the slug-local copy and falls
        # back to the skill dir. When NEITHER dir has the file the tag can only
        # 404, and re-stamping a missing asset used to pull the stamp from the
        # clock — making the whole document byte-different on every request.
        # Strip the tag in that case; otherwise stamp it from the copy that
        # will actually be served.
        try:
            dgplot_local = _contained_path(self.artifact_dir, "diagram-plot.js")
            if not self._is_public_static(dgplot_local.relative_to(self.artifact_dir.resolve()).as_posix()):
                dgplot_local = None
        except PermissionError:
            dgplot_local = None
        dgplot_skill = (self.skill_dir / "diagram-plot.js") if self.skill_dir else None
        dgplot = dgplot_local if dgplot_local is not None and dgplot_local.exists() else (
            dgplot_skill if (dgplot_skill and dgplot_skill.exists()) else None)
        if dgplot is not None:
            html = html.replace(
                'src="../diagram-plot.js"',
                f'src="{base}/assets/{_mtime_stamp(dgplot)}/diagram-plot.js"')
        else:
            html = html.replace('<script src="../diagram-plot.js"></script>', "")

        return 200, html.encode("utf-8"), "text/html; charset=utf-8"

    def _serve_skill_asset(self, rel: str):
        """Serve shell.js / shell.css / adapter.js — shared, version-stable
        chrome assets that live once in the skill dir, not per-slug."""
        if not self.skill_dir:
            self._respond(404, b"Not found")
            return
        target = (self.skill_dir / rel).resolve()
        try:
            target.relative_to(self.skill_dir.resolve())
        except ValueError:
            self._respond(403, b"Forbidden")
            return
        if not target.exists() or not target.is_file():
            self._respond(404, b"Not found")
            return
        try:
            data = target.read_bytes()
        except OSError:
            self._respond(500, b"Read error")
            return
        self._respond(200, data, _mime(target.suffix))

    def _serve_versioned_asset(self, name: str, stamp: str):
        """Serve a whitelisted asset from a /assets/<stamp>/<name> URL.

        Reject stale or invented stamps rather than caching different bytes forever.
        diagram-plot.js prefers the slug-local copy (that fork is what the
        live content renders with today; _serve_static serves it for the
        legacy bare path), falling back to the skill-dir copy. The other
        assets are skill-dir chrome.
        """
        candidates = []
        if name == "diagram-plot.js":
            try:
                local = _contained_path(self.artifact_dir, name)
                if self._is_public_static(local.relative_to(self.artifact_dir.resolve()).as_posix()):
                    candidates.append(local)
            except PermissionError:
                pass
        if self.skill_dir:
            try:
                candidates.append(_contained_path(self.skill_dir, name))
            except PermissionError:
                pass
        for target in candidates:
            if target.exists() and target.is_file():
                try:
                    data = _asset_bytes(target)
                except OSError:
                    continue
                if stamp != _asset_stamp(data):
                    return self._respond(404, b"Asset hash mismatch", cache_control="no-store")
                packed = _asset_gzip(data) if (_mime(target.suffix).split(";", 1)[0] in _COMPRESSIBLE
                                               and _accepts_gzip(self.headers.get("Accept-Encoding", ""))) else None
                self._respond(200, data, _mime(target.suffix), cache_control=_IMMUTABLE, representation=packed)
                return
        self._respond(404, b"Not found")

    def _v2_post_comments(self, parsed):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            self._respond(400, f'{{"error":"invalid json: {exc}"}}'.encode())
            return

        # Whole-store replacement is restricted to local non-browser callers.
        if isinstance(payload, dict) and (
            "schema_version" in payload or all(isinstance(v, list) for v in payload.values())
        ):
            if (not self._is_direct_loopback_request() or self.headers.get("Origin")
                    or self.headers.get("Sec-Fetch-Site")):
                self._respond(403, b'{"error":"whole-store replacement requires a local non-browser caller"}')
                return
            try:
                from .cold import attach
                store = attach(self.artifact_dir, _validate_store(payload))  # a "cold" summary must match its file
            except ValueError as exc:
                return self._respond(400, json.dumps({"error": str(exc)}).encode())
            with _locked_store(self.artifact_dir):
                self._v2_save(store)
            _bus_append(self.bus_dir, self.slug, {
                "event": "bulk_overwrite",
                "comment_count": sum(len(v) for v in store["anchors"].values()),
            })
            self._respond(200, b'{"ok":true,"mode":"bulk"}', "application/json")
            return

        # V2 single-comment create
        if not isinstance(payload, dict):
            self._respond(400, b'{"error":"expected object"}')
            return
        anchor_id = payload.get("anchor_id") or payload.get("sectionId") or payload.get("nodeId")
        text = (payload.get("text") or "").strip()
        if not anchor_id or not text:
            self._respond(400, b'{"error":"anchor_id and text required"}')
            return

        identity = self._identity()
        author = identity["email"] or "anonymous"

        try:
            with _locked_store(self.artifact_dir):
                meta = self._read_meta()
                store = self._v2_load()
                comment = self._new_comment_from_payload(payload, identity, meta, store)
                typed = _typed(payload, author)
                if typed:
                    comment["typed"] = typed
                    same = next((c for area in ("anchors", "archived") for items in store[area].values() for c in items if _holds(c, typed, author)), None)
                else:  # em5q: the same general feedback, still unsent, is that comment again (see _v2_post_reply).
                    same = next((c for c in store["anchors"].get(anchor_id, []) if str(anchor_id).startswith("general:")
                                 and all(c.get(k) == comment.get(k) for k in ("author", "doc", "version", "text"))
                                 and c.get("status") == "open" and not c.get("flagged_for_session")), None)
                if not same and _buried(store, typed):
                    return self._respond(409, b'{"error":"it was deleted somewhere else"}')
                if same:
                    return self._respond(201, json.dumps(same, ensure_ascii=False).encode(), "application/json")
                _assign_item_number(store, comment, comment.get("number"))
                store["anchors"].setdefault(anchor_id, []).append(comment)
                self._v2_save(store)
        except DecisionRequestError as exc:
            self._respond(exc.status, json.dumps({"error": str(exc)}).encode())
            return
        except (OSError, ValueError) as exc:
            self._respond(500, json.dumps({"error": f"write error: {exc}"}).encode())
            return

        version = comment["version"]
        session = self._session_fields()
        _bus_append(self.bus_dir, self.slug, {
            "event": "comment_created",
            "comment_id": comment["id"],
            "anchor_id": anchor_id,
            "author": author,
            "version": version,
            "target": comment.get("target"),
            **({"decision_requested": True} if comment.get("decision_request") else {}),
            **session,
        })
        if comment.get("decision_request"):
            _bus_append(self.bus_dir, self.slug, {**_decision_requested_event(comment, author), **session})
        print(f"  POST /api/comments → {comment['id']} by {author} on {anchor_id} ({version})"
              + (" [decision card]" if comment.get("decision_request") else ""), flush=True)
        self._respond(201, json.dumps(comment, ensure_ascii=False).encode(), "application/json")

    def _new_comment_from_payload(self, payload: dict, identity: dict, meta: dict, store: dict | None = None, *, ready=False) -> dict:
        """Build a fresh v2 comment from a create payload (single or batch).

        Caller validates anchor_id/text and holds _STORE_LOCK. Raises
        DecisionRequestError (400/413) when the payload's decision_request is
        malformed or oversized — nothing is written in that case.
        """
        anchor_id = payload.get("anchor_id") or payload.get("sectionId") or payload.get("nodeId")
        author = identity["email"] or "anonymous"
        browser = not (self._is_direct_loopback_request() and not self.headers.get("Origin")
                       and not self.headers.get("Sec-Fetch-Site"))
        if any(key in payload for key in ("fixed", "fixed_history", "reopened", "round_pending")):
            raise DecisionRequestError("finding lifecycle fields require the storage API", 403)
        if browser and "finding" in payload:
            raise DecisionRequestError("finding authoring requires a local caller", 403)
        category_fields = self._comment_category_fields(payload)
        if browser:
            self._check_browser_category(category_fields, str(anchor_id or ""), store or {})
        if "doc" in category_fields:
            from .categories import plan_meta
            try:
                plan = plan_meta(self.artifact_dir, category_fields["doc"][5:])
            except (KeyError, ValueError) as exc:
                raise DecisionRequestError("unknown plan document") from exc
            meta = {**meta, "current": plan["current"]}
            version = payload.get("version") or plan["current"]
            if version not in {item.get("version") for item in plan["history"]}:
                raise DecisionRequestError("unknown plan version")
        author_name = identity["name"] or (payload.get("author_name") if identity["authenticated"] else None)
        version = payload.get("version", "v1")
        if meta.get("current"):
            version = payload.get("version") or meta["current"]
        comment = {
            "id": payload.get("id") or _new_id(),
            "anchor_id": anchor_id,
            "anchor_label": payload.get("anchor_label") or payload.get("sectionLabel"),
            "text": (payload.get("text") or "").strip(),
            "author": author,
            "author_email": identity["email"],
            "author_name": author_name,
            "created_at": _now_iso(),
            "version": version,
            "status": "open",
            "response_text": None,
            "replies": [],
            **category_fields,
        }
        number = _normalize_item_number(payload.get("number"))
        if number is not None:
            comment["number"] = number
        # Granular sub-anchor selector captured client-side at click
        # time (inner element id / relative CSS path / text quote /
        # click offset). Stored verbatim; size-capped defensively.
        target = payload.get("target")
        if isinstance(target, dict) and len(json.dumps(target)) <= 4096:
            comment["target"] = target
        # v2.19: a card can be posed in the same call that creates the
        # comment (previously a mandatory second PUT). Same validation as PUT.
        if payload.get("decision_request") is not None:
            comment["decision_request"] = _normalize_decision_request(payload["decision_request"])
        if comment.get("decision_request") and not human(author) and not comment.get("doc") and comment.get("category", "review") == "review":
            from .review_versions import draft_path, require_draft
            try:
                require_draft(meta, version)
                if not ready and draft_path(self.artifact_dir, version).exists():
                    raise ValueError("Review cards go live with their version · fix: annotate publish PAGE --from page.md")
            except ValueError as exc:
                raise DecisionRequestError(str(exc), 409) from exc
        if human(author):
            comment["agent_snapshot"] = None
        return comment

    def _v2_post_comments_batch(self, parsed):
        """POST /api/comments/batch — create (or idempotently update) many
        comments under ONE store lock.

        Body: {"items": [{anchor_id, text, version?, decision_request?,
                          anchor_label?, target?}, ...],
               "idempotency": "anchor" | null}
        With idempotency == "anchor", an existing non-archived comment by the
        SAME author on the SAME anchor_id that already carries a
        decision_request is updated in place (text + decision_request) rather
        than duplicated — so an agent can re-run `cli.py ask` safely.
        Validation is all-or-nothing: a bad item (400/413) rejects the whole
        batch before anything is written.
        """
        payload, err = self._read_json_body()
        if err:
            return
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            self._respond(400, b'{"error":"items list required"}')
            return
        items = payload["items"]
        publication = payload.get("publish_version")
        if not items and not publication:
            self._respond(400, b'{"error":"items must not be empty"}')
            return
        idempotency = payload.get("idempotency")
        if idempotency not in (None, "anchor"):
            self._respond(400, b'{"error":"idempotency must be \\"anchor\\" or null"}')
            return
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                self._respond(400, json.dumps({"error": f"items[{i}] must be an object"}).encode())
                return
            aid = it.get("anchor_id") or it.get("sectionId") or it.get("nodeId")
            if not aid or not (it.get("text") or "").strip():
                self._respond(400, json.dumps({"error": f"items[{i}]: anchor_id and text required"}).encode())
                return

        identity = self._identity()
        author = identity["email"] or "anonymous"
        created_events = []
        ids = []
        created = 0
        updated = 0
        try:
            with _locked_store(self.artifact_dir):
                meta = self._read_meta()
                if publication:
                    from .review_versions import fingerprint, read_draft, require_draft
                    if (not self._is_direct_loopback_request() or self.headers.get("Origin")
                            or self.headers.get("Sec-Fetch-Site") or not isinstance(publication, dict)):
                        raise DecisionRequestError("publishing requires a local agent", 403)
                    version = publication.get("version")
                    try:
                        require_draft(meta, version)
                        draft = read_draft(self.artifact_dir, version)
                        if (not draft.get("verified") or publication.get("preview") != draft["preview"]
                                or draft.get("fingerprint") != fingerprint(self.artifact_dir, version)):
                            raise ValueError("server checks must pass before publishing")
                    except (OSError, ValueError) as exc:
                        raise DecisionRequestError(str(exc), 409) from exc
                    if any(it.get("version") != version for it in items):
                        raise DecisionRequestError("every card must belong to the version being published")
                    cards_file = self.artifact_dir / "versions" / f"{version}.cards.json"
                    expected = json.loads(cards_file.read_text()) if cards_file.exists() else []
                    if [(it.get("anchor_id"), it.get("number")) for it in items] != [
                            (it.get("anchor_id"), it.get("number")) for it in expected]:
                        raise DecisionRequestError("seed every staged card before publishing; regenerate the complete round")
                store = self._v2_load()
                from .cold import anchor_items
                # Validate everything first so a 413 on item 3 never leaves
                # items 1-2 half-committed.
                built = []
                for it in items:
                    built.append(self._new_comment_from_payload(it, identity, meta, store, ready=bool(publication)))
                if publication:
                    from .decision_quality import card_refusal, page_anchors
                    anchors = page_anchors(_version_file(self.artifact_dir, version).read_text())
                    for fresh in built:
                        refusal = card_refusal(fresh, anchors)
                        if refusal:
                            raise DecisionRequestError(refusal)
                now = _now_iso()
                for it, fresh in zip(items, built):
                    aid = fresh["anchor_id"]
                    existing = None
                    if idempotency == "anchor" and fresh.get("decision_request"):
                        for c in anchor_items(store, aid, lambda c: True):
                            shared_decision = (
                                author.startswith("agent:") and str(c.get("author") or "").startswith("agent:")
                                and type(fresh.get("number")) is int
                                and c.get("number") == fresh["number"]
                                and aid == f"d:q{fresh['number']}"
                            )
                            # A card on another document (a plan) with the same
                            # anchor and number is a different card.
                            if (c.get("status") not in ("archived", "resolved_in_version")
                                    and (c.get("author") == author or shared_decision)
                                    and c.get("decision_request") and c.get("doc") == fresh.get("doc")
                                    and (c.get("version") == fresh.get("version") or (not publication and _can_withdraw(c)))):
                                existing = c
                                break
                    if existing is not None:
                        _assign_item_number(store, existing, fresh.get("number"), existing=True)
                        existing.setdefault("origin_id", existing["id"])
                        # A card carried into a newer version and then asked
                        # a different question is a new question: its old
                        # verdict answered the old one. Keep that verdict in
                        # decision_history and put the card back in front of
                        # the reviewer. Re-running `ask` with the same
                        # question (requested_at aside) leaves verdicts alone.
                        # An unsent pick is the reviewer's current choice: it
                        # stays on the card until Send or Discard.
                        prior = existing.get("decision")
                        reposed = (
                            isinstance(prior, dict)
                            and not prior.get("round_pending")
                            and existing.get("carried_at")
                            and existing["carried_at"] >= (prior.get("ts") or "")
                            and _decision_request_changed(existing.get("decision_request"),
                                                          fresh["decision_request"])
                        )
                        if reposed:
                            existing.setdefault("decision_history", []).append(prior)
                            existing.pop("decision", None)
                            existing["status"] = "open"
                            existing["reposed_at"] = now
                        existing["text"] = fresh["text"]
                        existing["decision_request"] = fresh["decision_request"]
                        if existing.get("version") != fresh.get("version"):
                            existing.setdefault("origin_version", existing.get("version"))
                            existing["version"] = fresh.get("version")
                        for field in ("category", "doc", "finding"):
                            if field in fresh:
                                existing[field] = fresh[field]
                        if fresh.get("number") is not None:
                            existing["number"] = fresh["number"]
                        if fresh.get("anchor_label"):
                            existing["anchor_label"] = fresh["anchor_label"]
                        existing["edited_at"] = now
                        existing["edited_by"] = author
                        existing["edited_by_email"] = identity["email"]
                        existing["edited_by_name"] = fresh.get("author_name")
                        updated += 1
                        ids.append(existing["id"])
                        created_events.append(("comment_updated", existing))
                    else:
                        if idempotency == "anchor" and fresh.get("decision_request"):
                            lineage = [c for c in anchor_items(store, aid, lambda c: True)
                                       if c.get("decision_request") and (c.get("author") == author or (publication and str(c.get("author", "")).startswith("agent:")))
                                       and c.get("doc") == fresh.get("doc")
                                       and (it.get("number") is None or c.get("number") == fresh.get("number"))]
                            roots = {c.get("origin_id") or c["id"] for c in lineage}
                            if len(roots) == 1:
                                from .approval_catalog import item_id
                                prior = lineage[-1]
                                fresh["origin_id"] = prior.get("origin_id") or prior["id"]
                                fresh["origin_item_id"] = item_id(prior)
                                # The reviewer set this question aside; asking it
                                # again in a new version keeps it set aside. Older
                                # copies count too: before 2.29.0 a re-ask dropped the mark.
                                for c in reversed(lineage):
                                    if (c.get("decision") or {}).get("verdict") or c.get("answer_later") is False:
                                        break
                                    if _is_set_aside(c):
                                        fresh["answer_later"] = c["answer_later"]
                                        break
                                if publication and _can_withdraw(prior):
                                    prior["status"] = "addressed_by_agent"
                                    prior["response_text"] = f"Asked again in {version}."
                                if publication:
                                    newest = _newest_unsent_answer(lineage)
                                    for prior in lineage:
                                        _carry_unsent_feedback(prior, fresh, prior is newest)
                                answered = next((c for c in reversed(lineage) if _sent_decision(c)), None)
                                if answered and _share_answer(answered, fresh) and publication:
                                    # The new copy shows the answer now; older open copies of it would pile up (4jz7).
                                    sent = _sent_decision(answered)
                                    for old in lineage:
                                        # A reviewer's follow-up after the answer is not carried: that thread stays waiting.
                                        follow_up = any(max(_iso_timestamp(r.get("ts")), _iso_timestamp(r.get("edited_at")))
                                                        >= _iso_timestamp(sent.get("ts")) for r in _reviewer_notes(old))
                                        if (old.get("status", "open") == "open" and not follow_up
                                                and not (old.get("decision") or {}).get("round_pending")
                                                and _decision_key(_sent_decision(old)) == _decision_key(sent)):
                                            old["status"] = "addressed_by_agent"
                                            old["response_text"] = old.get("response_text") or f"Asked again in {version}."
                                            if isinstance(old.get("agent_snapshot"), dict):
                                                old["agent_snapshot"]["status"] = "addressed_by_agent"
                        _assign_item_number(store, fresh, fresh.get("number"))
                        store["anchors"].setdefault(aid, []).append(fresh)
                        created += 1
                        ids.append(fresh["id"])
                        created_events.append(("comment_created", fresh))
                if publication:
                    from .review_versions import activate
                    old_store = self._store_path().read_bytes() if self._store_path().exists() else None
                    old_meta = self._meta_path().read_bytes() if self._meta_path().exists() else None
                    current = self.artifact_dir / "current.html"
                    old_link = os.readlink(current) if current.is_symlink() else None
                    old_current = current.read_bytes() if old_link is None and current.exists() else None
                    try:
                        from .cli import _withdraw_unasked_store
                        _withdraw_unasked_store(store, version,
                            {it["anchor_id"] for it in items}, {it["number"] for it in items if it.get("number")})
                        self._v2_save(store)
                        activate(self.artifact_dir, version)
                    except (OSError, ValueError):
                        from .store import write_bytes as _atomic_bytes
                        for path, data in ((self._store_path(), old_store), (self._meta_path(), old_meta)):
                            if data is None:
                                from .store import remove
                                remove(path)
                            else:
                                _atomic_bytes(path, data)
                        current = self.artifact_dir / "current.html"
                        current.unlink(missing_ok=True)
                        if old_link is not None:
                            current.symlink_to(old_link)
                        elif old_current is not None:
                            _atomic_bytes(current, old_current)
                        type(self)._store_snapshot = None
                        type(self)._store_responses.clear()
                        raise
                else:
                    self._v2_save(store)
        except DecisionRequestError as exc:
            self._respond(exc.status, json.dumps({"error": str(exc)}).encode())
            return
        except OSError as exc:
            self._respond(500, f'{{"error":"write error: {exc}"}}'.encode())
            return

        session = self._session_fields()
        if publication:
            owner = meta.get("owner") if isinstance(meta.get("owner"), dict) else {}
            _bus_append(self.bus_dir, self.slug, {"event": "version_published", "version": version,
                        "label": draft.get("label", ""),
                        "owner_session": owner.get("owner_session") or session.get("session_id") or "unknown", **session})
        for kind, c in created_events:
            ev = {
                "event": kind,
                "comment_id": c["id"],
                "anchor_id": c["anchor_id"],
                "author": author,
                "version": c.get("version"),
                "batch": True,
                **session,
            }
            if kind == "comment_created":
                ev["target"] = c.get("target")
            else:
                ev["old_status"] = c.get("status")
                ev["new_status"] = c.get("status")
            if c.get("decision_request"):
                ev["decision_requested"] = True
            _bus_append(self.bus_dir, self.slug, ev)
            if c.get("decision_request"):
                _bus_append(self.bus_dir, self.slug, {**_decision_requested_event(c, author), **session})
        _bus_append(self.bus_dir, self.slug, {
            "event": "comments_seeded",
            "comment_ids": ids,
            "created": created,
            "updated": updated,
            "by": author,
            **session,
        })
        print(f"  POST /api/comments/batch → created={created} updated={updated} by {author}", flush=True)
        self._respond(200, json.dumps({
            "ids": ids, "created": created, "updated": updated,
        }, ensure_ascii=False).encode(), "application/json")

    def _v2_put_comment(self, comment_id: str, parsed):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            self._respond(400, f'{{"error":"invalid json: {exc}"}}'.encode())
            return
        if not isinstance(payload, dict):
            self._respond(400, b'{"error":"expected object"}')
            return

        new_status = payload.get("status")
        if new_status is not None:
            new_status = _coerce_status(new_status)
            if new_status not in (
                "open", "addressed_by_agent", "resolved_in_version",
                "user_confirmed", "archived",
            ):
                self._respond(400, b'{"error":"invalid status"}')
                return
        resolution_version = payload.get("resolved_in_version")
        resolution_anchor = payload.get("resolution_anchor_id")
        if new_status == "resolved_in_version":
            if not isinstance(resolution_version, str) or not resolution_version.strip():
                self._respond(400, b'{"error":"resolved_in_version required"}')
                return
            if not isinstance(resolution_anchor, str) or not resolution_anchor.strip():
                self._respond(400, b'{"error":"resolution_anchor_id required"}')
                return
            resolution_version = resolution_version.strip()
            resolution_anchor = resolution_anchor.strip()


        carry_forward = payload.get("carry_forward")
        carry_version = carry_anchor = None
        if carry_forward is not None:
            if not isinstance(carry_forward, dict):
                self._respond(400, b'{"error":"carry_forward must be an object"}')
                return
            carry_version = carry_forward.get("version")
            carry_anchor = carry_forward.get("anchor_id")
            if not isinstance(carry_version, str) or not carry_version.strip():
                self._respond(400, b'{"error":"carry_forward.version required"}')
                return
            if not isinstance(carry_anchor, str) or not carry_anchor.strip():
                self._respond(400, b'{"error":"carry_forward.anchor_id required"}')
                return
            carry_version = carry_version.strip()
            carry_anchor = carry_anchor.strip()
            if not _version_has_anchor(self.artifact_dir, carry_version, carry_anchor):
                self._respond(400, _anchor_miss(self.artifact_dir, carry_version,
                                                carry_anchor, "carry"))
                return
            if new_status is not None:
                self._respond(400, b'{"error":"carry_forward owns the status transition"}')
                return
        try:
            item_number = _normalize_item_number(payload.get("number"))
        except DecisionRequestError as exc:
            self._respond(exc.status, json.dumps({"error": str(exc)}).encode())
            return
        identity = self._identity()
        author = identity["email"] or "anonymous"

        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            found = None
            for anchor_id, items in store["anchors"].items():
                for c in items:
                    if c.get("id") == comment_id:
                        found = (anchor_id, c)
                        break
                if found:
                    break
            if not found:
                self._respond(404, b'{"error":"not found"}')
                return
            anchor_id, c = found
            local_authoring = (self._is_direct_loopback_request() and not self.headers.get("Origin")
                               and not self.headers.get("Sec-Fetch-Site"))
            if not local_authoring and (
                    any(key in payload for key in ("decision_request", "response_text", "resolved_in_version", "carry_forward", "number",
                                                   "fixed", "fixed_history", "reopened", "round_pending", "category", "doc", "finding"))
                    or new_status in ("addressed_by_agent", "resolved_in_version")
                    or ("text" in payload and c.get("author") != author)):
                self._respond(403, b'{"error":"reviewers can answer questions and edit their own comments; agent authoring requires a local caller"}')
                return
            if (not human(author) and c.get("decision_request") and not c.get("doc")
                    and c.get("category", "review") == "review"
                    and (any(k in payload for k in ("text", "number", "category", "doc", "target", "reanchor", "carry_forward"))
                         or payload.get("decision_request") is not None)):
                from .review_versions import require_draft
                try:
                    require_draft(self._read_meta(), c.get("version"))
                except ValueError as exc:
                    return self._respond(409, json.dumps({"error": str(exc)}).encode())
            if item_number is not None:
                try:
                    _assign_item_number(store, c, item_number, existing=True)
                except DecisionRequestError as exc:
                    return self._respond(exc.status, json.dumps({"error": str(exc)}).encode())
            if new_status == "resolved_in_version":
                own_resolution = False
                if payload.get("resolve_own_anchor") is True and resolution_anchor == c.get("anchor_id"):
                    try:
                        own_resolution = _version_file(self.artifact_dir, resolution_version).is_file()
                    except (OSError, ValueError):
                        pass
                if not own_resolution and not _version_has_anchor(self.artifact_dir, resolution_version, resolution_anchor):
                    self._respond(400, _anchor_miss(self.artifact_dir, resolution_version,
                                                    resolution_anchor, "resolution"))
                    return
            # What the reviewer changes here: a pin's place alone is no edit, and a Save without a change is nothing at all.
            changes = payload.keys() - {"author", "author_name", "author_email", "typed", "over", "again", "stood"} if human(author) else set()
            typed = _typed(payload, author) if "text" in payload else []
            if _holds(c, typed, author):
                return self._respond(200, json.dumps(c, ensure_ascii=False).encode(), "application/json")
            if human(author) and _overtaken(payload, [c.get("text") if "text" in payload else c.get("status", "open")]):
                return self._respond(409, json.dumps({"error": "it was changed somewhere else", "card": c}, ensure_ascii=False).encode())
            if human(author) and (why := _finished_since(payload, store, c, self._version_order())):
                return self._respond(409, json.dumps({"error": why, "card": c, "finished": True}, ensure_ascii=False).encode())
            if typed:
                c["typed"] = [*_ids_of(c), *typed]
            if (changes and changes <= {"text", "status"} and "text" in changes and c.get("flagged_for_session")
                    and str(payload["text"] or "").strip() == c.get("text")):
                if typed:
                    self._v2_save(store)
                return self._respond(200, json.dumps(c, ensure_ascii=False).encode(), "application/json")
            only_moved = bool(changes) and changes <= {"anchor_id", "anchor_label", "target", "reanchor"}
            try:
                c.update(self._comment_category_fields(payload))
            except DecisionRequestError as exc:
                return self._respond(exc.status, json.dumps({"error": str(exc)}).encode())
            remember(c, author)
            old_status = c.get("status")
            submitted_status = (comment_view(c) or {}).get("status") if not human(author) else old_status
            if new_status == "addressed_by_agent" and submitted_status == "user_confirmed":
                self._respond(
                    409,
                    b'{"error":"addressed_by_agent cannot demote user_confirmed"}',
                )
                return
            if carry_forward is not None and submitted_status == "user_confirmed":
                self._respond(
                    409,
                    b'{"error":"carry_forward cannot demote user_confirmed"}',
                )
                return
            if "decision_request" in payload and payload["decision_request"] is None:
                try:
                    _withdraw_decision(c, payload.get("withdraw_reason", "withdrawn by agent"), author)
                except DecisionRequestError as exc:
                    return self._respond(exc.status, json.dumps({"error": str(exc)}).encode())
            if new_status:
                c["status"] = new_status
                if human(author) and human(c.get("author")) and new_status == "open" != old_status:
                    c["flagged_for_session"] = False  # opened again: it goes with the next Send
            if item_number is not None:
                c["number"] = item_number
            resolved_now = new_status == "resolved_in_version"
            if resolved_now:
                c["resolved_in_version"] = resolution_version
                c["resolution_anchor_id"] = resolution_anchor
                c["resolved_at"] = _now_iso()
                c["resolved_by"] = author
                for later in _inheriting_copies(store, c, self._version_order()):
                    later.update({k: c[k] for k in ("status", "resolved_in_version", "resolution_anchor_id",
                                                    "resolved_at", "resolved_by")})
                    if isinstance(later.get("agent_snapshot"), dict):
                        later["agent_snapshot"]["status"] = c["status"]
                # An unsent pick keeps round_pending: it still goes with Send.
            if "response_text" in payload:
                c["response_text"] = payload["response_text"]
            if "text" in payload:
                was, c["text"] = c.get("text"), (payload["text"] or "").strip()
                # A reviewer's edit goes with the next Send, even one made within
                # the same second as the last (timestamps are whole seconds).
                if not str(author).startswith("agent:") and c["text"] != was:
                    c["flagged_for_session"] = False
                    if c.get("flagged_at"):
                        c["edited_since"] = c["flagged_at"]
            # Re-anchoring (manual re-pin or agent migration): a NEW granular
            # target and its provenance. The creation-time record fields are
            # never rewritten; these are additive facts with their own
            # strategy/confidence trail.
            repinned = False
            if isinstance(payload.get("target"), (dict, type(None))) and "target" in payload:
                if payload["target"] is None or len(json.dumps(payload["target"])) <= 4096:
                    c["target"] = payload["target"]
                    repinned = True
            if isinstance(payload.get("reanchor"), dict) and len(json.dumps(payload["reanchor"])) <= 2048:
                c["reanchor"] = payload["reanchor"]
            # decision_request: an agent posing a one-click accept/reject/
            # comment question on this card. Explicit null clears it (e.g.
            # the agent withdraws the question). v2.19: validated by the
            # shared normalizer (same as POST create/batch); an oversized
            # or malformed request is REJECTED (413/400) instead of being
            # silently dropped with a 200.
            decision_posed = False
            if "decision_request" in payload:
                dr = payload["decision_request"]
                if dr is not None:
                    try:
                        c["decision_request"] = _normalize_decision_request(dr)
                    except DecisionRequestError as exc:
                        self._respond(exc.status, json.dumps({"error": str(exc)}).encode())
                        return
                    decision_posed = True
            carried_now = carry_forward is not None
            if carried_now:
                carried_at = _now_iso()
                c.setdefault("origin_id", c["id"])
                c.setdefault("origin_version", c.get("version"))
                c.setdefault("origin_anchor_id", anchor_id)
                c.setdefault("carry_history", []).append({
                    "from_version": c.get("version"),
                    "from_anchor_id": anchor_id,
                    "to_version": carry_version,
                    "to_anchor_id": carry_anchor,
                    "ts": carried_at,
                    "by": author,
                })
                c["version"] = carry_version
                c["carried_to_version"] = carry_version
                c["carried_to_anchor_id"] = carry_anchor
                c["carried_at"] = carried_at
                c["carried_by"] = author
                c["status"] = "open"
            new_anchor = carry_anchor if carried_now else payload.get("anchor_id")
            if isinstance(new_anchor, str) and new_anchor and new_anchor != anchor_id:
                store["anchors"][anchor_id].remove(c)
                if not store["anchors"][anchor_id]:
                    del store["anchors"][anchor_id]
                store["anchors"].setdefault(new_anchor, []).append(c)
                c["anchor_id"] = new_anchor
                if payload.get("anchor_label"):
                    c["anchor_label"] = payload["anchor_label"]
                anchor_id = new_anchor
                repinned = True
            if not only_moved:
                c["edited_at"] = _now_iso()
                c["edited_by"] = author
                c["edited_by_email"] = identity["email"]
                c["edited_by_name"] = identity["name"] or (payload.get("author_name") if identity["authenticated"] else None)
            if not human(author) and isinstance(c.get("agent_snapshot"), dict) and old_status != c.get("status"):
                c["agent_snapshot"]["status"] = c.get("status")
            self._v2_save(store)

        session = self._session_fields()
        _bus_append(self.bus_dir, self.slug, {
            "event": "comment_updated",
            "comment_id": comment_id,
            "anchor_id": anchor_id,
            "old_status": old_status,
            "new_status": c.get("status"),
            "author": author,
            **({"repinned": True, "target": c.get("target")} if repinned else {}),
            **({"decision_requested": True} if decision_posed else {}),
            **session,
        })
        if resolved_now:
            _bus_append(self.bus_dir, self.slug, {
                "event": "comment_resolved",
                "comment_id": comment_id,
                "anchor_id": anchor_id,
                "resolved_in_version": resolution_version,
                "resolution_anchor_id": resolution_anchor,
                "author": author,
                **session,
            })
        if carried_now:
            _bus_append(self.bus_dir, self.slug, {
                "event": "comment_carried_forward",
                "comment_id": comment_id,
                "from_version": c.get("origin_version"),
                "from_anchor_id": c.get("origin_anchor_id"),
                "to_version": carry_version,
                "to_anchor_id": carry_anchor,
                "author": author,
                **session,
            })
        if decision_posed:
            _bus_append(self.bus_dir, self.slug, {**_decision_requested_event(c, author), **session})
        print(f"  PUT /api/comments/{comment_id} → status={c.get('status')} by {author}", flush=True)
        self._respond(200, json.dumps(c, ensure_ascii=False).encode(), "application/json")

    def _v2_post_reply(self, comment_id: str, parsed):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            self._respond(400, f'{{"error":"invalid json: {exc}"}}'.encode())
            return
        text = (payload.get("text") or "").strip()
        if not text:
            self._respond(400, b'{"error":"text required"}')
            return
        identity = self._identity()
        author = identity["email"] or "anonymous"
        reply = {
            "author": author,
            "author_email": identity["email"],
            "author_name": identity["name"] or (payload.get("author_name") if identity["authenticated"] else None),
            "text": text,
            "ts": _now_iso(),
            **({} if author.startswith("agent:") else {"sent_at": None}),
        }
        typed = _typed(payload, author)
        if typed:
            reply["typed"] = typed

        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            found = None
            auto_reopened = False
            reopened_from = None
            answered_by_reply = None
            same = None
            for anchor_id, items in store["anchors"].items():
                for c in items:
                    if c.get("id") == comment_id:
                        same = (_buried(c, typed) or any(_holds(t, typed, author) for t in _texts(c)) if typed
                                else _same_unsent_note(c, author, text) or _same_unsent_answer(c, author, ("comment", None), text, True))
                        if same:
                            found = (anchor_id, c)
                            break
                        if why := _finished_since(payload, store, c, self._version_order()):
                            return self._respond(409, json.dumps({"error": why, "card": c, "finished": True}, ensure_ascii=False).encode())
                        remember(c, author)
                        c.setdefault("replies", []).append(reply)
                        # T9: a USER reply on an agent-addressed comment is
                        # itself the reopen signal — the user shouldn't need
                        # a second action. Agent replies (author "agent:*",
                        # same convention the shell's ball-in-court logic
                        # uses) never auto-reopen.
                        if c.get("status") in ("addressed_by_agent", "resolved_in_version") \
                                and not author.startswith("agent:"):
                            reopened_from = c.get("status")
                            c["status"] = "open"
                            c["reopened_at"] = _now_iso()
                            c["reopened_by"] = author
                            if reopened_from == "resolved_in_version":
                                c["resolution_reopened_at"] = c["reopened_at"]
                                c["resolution_reopened_by"] = author
                            auto_reopened = True
                        # A reviewer's reply on an unanswered question IS the
                        # answer (Chang, 2026-09-23: a reply kept the card in
                        # "Needs my review"). Record it as the free-text verdict
                        # so every readout agrees the ball is with the agent.
                        if (c.get("decision_request") and not author.startswith("agent:")
                                and c.get("status") not in ("archived", "resolved_in_version")
                                and not self._is_answered(c.get("decision"))
                                and not _overtaken(payload, _answer_names(c.get("decision")))):  # its answer was taken back since: a note
                            prior = c.get("decision")
                            if prior is not None:
                                c.setdefault("decision_history", []).append(prior)
                            c["decision"] = {"id": uuid.uuid4().hex, "verdict": "comment", "text": text,
                                             "ts": reply["ts"], "by": author, "via": "reply", "round_pending": True}
                            latency_s = _decision_latency_s(c, reply["ts"])
                            if latency_s is not None:
                                c["decision"]["latency_s"] = latency_s
                            answered_by_reply = c.get("status")
                            c["status"] = "open"
                        found = (anchor_id, c)
                        break
                if found:
                    break
            if not found:
                self._respond(404, b'{"error":"not found"}')
                return
            if same:
                return self._respond(200, json.dumps(found[1], ensure_ascii=False).encode(), "application/json")
            self._v2_save(store)

        _bus_append(self.bus_dir, self.slug, {
            "event": "comment_reply",
            "comment_id": comment_id,
            "anchor_id": found[0],
            "author": author,
            **({"auto_reopened": True, "old_status": reopened_from,
                "new_status": "open"} if auto_reopened else {}),
            **self._session_fields(),
        })
        if answered_by_reply is not None:
            decision = found[1]["decision"]
            _bus_append(self.bus_dir, self.slug, {
                "event": "comment_updated",
                "comment_id": comment_id,
                "anchor_id": found[0],
                "old_status": answered_by_reply,
                "new_status": "open",
                "author": author,
                "decision": "comment",
                "via": "reply",
                **({"latency_s": decision["latency_s"]} if "latency_s" in decision else {}),
                **self._session_fields(),
            })
            print(f"  POST /api/comments/{comment_id}/reply → answered the card (by {author})",
                  flush=True)
        if auto_reopened:
            print(f"  POST /api/comments/{comment_id}/reply → user reply auto-reopened "
                  f"from {reopened_from} (by {author})", flush=True)
        self._respond(200, json.dumps(found[1], ensure_ascii=False).encode(), "application/json")

    def _v2_post_answer_later(self, comment_id: str, parsed):
        """Set an unanswered question aside, or bring it back: {"on": bool}.

        Page state only: no bus event and no edited_at, so Send and the agent
        never see it (Chang, 2026-10-31). Answering the card clears it.
        """
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except json.JSONDecodeError:
            payload = None
        if not isinstance(payload, dict) or not isinstance(payload.get("on"), bool):
            return self._respond(400, b'{"error":"expected {\"on\": true|false}"}')
        author = self._author(parsed)
        with self._store_response() as defer:
            store = self._v2_load()
            c = next((c for items in store["anchors"].values() for c in items if c.get("id") == comment_id), None)
            if c is None:
                return defer(404, b'{"error":"not found"}')
            if payload["on"]:
                if not _is_set_aside({**c, "answer_later": True}) or c.get("status") in ("archived", "addressed_by_agent", "resolved_in_version"):
                    return defer(409, b'{"error":"only an unanswered question can be answered later"}')
                c["answer_later"] = {"ts": _now_iso(), "by": author}
            elif not c.get("answer_later"):
                return defer(200, json.dumps(c, ensure_ascii=False).encode())
            else:
                c["answer_later"] = False  # brought back on purpose: a later re-ask must not restore an older mark
            self._v2_save(store)
        print(f"  POST /api/comments/{comment_id}/answer-later → {payload['on']} by {author}", flush=True)
        self._respond(200, json.dumps(c, ensure_ascii=False).encode(), "application/json")

    def _v2_post_archive(self, comment_id: str, parsed):
        author = self._author(parsed)
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            return self._respond(400, b'{"error":"expected a JSON object"}')
        # `annotate close`: archive only a card still unanswered and old enough, checked under the lock.
        older_than = payload.get("if_unanswered_older_than")
        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            archived = store.setdefault("archived", {})
            moved = None
            for anchor_id, items in list(store["anchors"].items()):
                for c in list(items):
                    if c.get("id") == comment_id:
                        if isinstance(older_than, (int, float)) and not isinstance(older_than, bool):
                            from .cli import _closable
                            if not _closable(c, older_than):
                                self._respond(409, b'{"error":"answered, or newer than asked: left as it is"}')
                                return
                        remember(c, author)
                        c["status"] = "archived"
                        if not human(author) and isinstance(c.get("agent_snapshot"), dict):
                            c["agent_snapshot"]["status"] = "archived"
                        c["archived_at"] = _now_iso()
                        c["archived_by"] = author
                        archived.setdefault(anchor_id, []).append(c)
                        items.remove(c)
                        if not items:
                            del store["anchors"][anchor_id]
                        moved = (anchor_id, c)
                        break
                if moved:
                    break
            if not moved:
                self._respond(404, b'{"error":"not found"}')
                return
            self._v2_save(store)
        _bus_append(self.bus_dir, self.slug, {
            "event": "comment_archived",
            "comment_id": comment_id,
            "anchor_id": moved[0],
            "author": author,
            **self._session_fields(),
        })
        self._respond(200, json.dumps(moved[1], ensure_ascii=False).encode(), "application/json")

    def _v2_post_accept(self, comment_id: str, parsed):
        """Accept & archive in one call: status -> user_confirmed, then
        immediately archived. Distinguishes 'user reviewed and accepted'
        from a raw archive of a still-open comment by recording
        accepted_at/accepted_by in addition to archived_at/archived_by.
        """
        author = self._author(parsed)
        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            archived = store.setdefault("archived", {})
            moved = None
            now = _now_iso()
            for anchor_id, items in list(store["anchors"].items()):
                for c in list(items):
                    if c.get("id") == comment_id:
                        remember(c, author)
                        c["status"] = "archived"
                        if not human(author) and isinstance(c.get("agent_snapshot"), dict):
                            c["agent_snapshot"]["status"] = "archived"
                        c["accepted_at"] = now
                        c["accepted_by"] = author
                        c["archived_at"] = now
                        c["archived_by"] = author
                        archived.setdefault(anchor_id, []).append(c)
                        items.remove(c)
                        if not items:
                            del store["anchors"][anchor_id]
                        moved = (anchor_id, c)
                        break
                if moved:
                    break
            if not moved:
                self._respond(404, b'{"error":"not found"}')
                return
            self._v2_save(store)
        _bus_append(self.bus_dir, self.slug, {
            "event": "comment_accepted",
            "comment_id": comment_id,
            "anchor_id": moved[0],
            "author": author,
            **self._session_fields(),
        })
        print(f"  POST /api/comments/{comment_id}/accept → archived by {author}", flush=True)
        self._respond(200, json.dumps(moved[1], ensure_ascii=False).encode(), "application/json")

    def _v2_post_restore(self, comment_id: str, parsed):
        author = self._author(parsed)
        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            archived = store.setdefault("archived", {})
            anchors = store.setdefault("anchors", {})
            moved = None
            for anchor_id, items in list(archived.items()):
                for c in list(items):
                    if c.get("id") == comment_id:
                        remember(c, author)
                        c["status"] = "open"
                        if not human(author) and isinstance(c.get("agent_snapshot"), dict):
                            c["agent_snapshot"]["status"] = "open"
                        c.pop("archived_at", None)
                        c.pop("archived_by", None)
                        c["restored_at"] = _now_iso()
                        c["restored_by"] = author
                        anchors.setdefault(anchor_id, []).append(c)
                        items.remove(c)
                        if not items:
                            del archived[anchor_id]
                        moved = (anchor_id, c)
                        break
                if moved:
                    break
            if not moved:
                self._respond(404, b'{"error":"not found"}')
                return
            self._v2_save(store)
        _bus_append(self.bus_dir, self.slug, {
            "event": "comment_restored",
            "comment_id": comment_id,
            "anchor_id": moved[0],
            "author": author,
            **self._session_fields(),
        })
        self._respond(200, json.dumps(moved[1], ensure_ascii=False).encode(), "application/json")

    # ── F1: Push-to-session routes ───────────────────────────────────
    def _compute_delivery(self) -> dict:
        """Monitor-lease/delivery mechanics shared by every push path (bulk,
        single, and decision). Callers append their own bus event with these
        fields spread in, then return the same dict (spread again) as the
        delivery portion of their HTTP response — keeps the wire contract
        (delivery/monitor_count/monitor_owner/delivery_id) identical across
        all three routes without duplicating the lease lookup three times.
        """
        _ensure_monitor_offset_baseline(self.bus_dir, self.slug)
        monitors = _active_monitor_leases(self.bus_dir, self.slug)
        monitor_count = len(monitors)
        monitor_owner = _public_monitor_owner(monitors[0] if monitors else None)
        delivery = "active_monitor" if monitor_count else "queued"
        return {
            "delivery": delivery,
            "monitor_count": monitor_count,
            "monitor_owner": monitor_owner,
            "delivery_id": uuid.uuid4().hex[:12],
        }

    def _v2_post_push_session(self, parsed):
        """Flag open comments with new activity and emit one session_push.

        This deliberately matches the shell badge's needsPush() contract.
        Returns the exact count and IDs delivered or queued for the session.
        """
        from .categories import validate_send
        author = self._author(parsed)
        payload, send, held = {}, {}, set()
        if self.headers.get("Content-Length", "0") not in ("", "0"):
            payload = self._bounded_json_body()
            if payload is None:
                return
            try:
                send = validate_send(payload)
            except ValueError as exc:
                return self._respond(400, json.dumps({"error": str(exc)}).encode())
            held = _held_ids(payload)
            if held is None:
                return self._respond(400, b'{"error":"held must be a list of comment ids"}')
        with _locked_store(self.artifact_dir):
            # Checked again under the lock: the page may have been frozen
            # while this request waited, and a push reaches the bus first.
            if self._refuse_moved_write("/api/push-session"):
                return
            store = self._v2_load()
            held = _hold_copies(store, held)
            held |= _after_press(payload, store, self._reviewer_authors(author))
            if again := self._sent_already(send, self._reviewer_authors(author), True):
                return self._respond(200, json.dumps({**again, "held_ids": sorted(held)}).encode())
            flagged_count = 0
            flagged_ids = []
            feedback = []
            now = _now_iso()
            for anchor_id, items in store.get("anchors", {}).items():
                for c in items:
                    if _comment_needs_push(c, self._reviewer_authors(author)) and c.get("id") not in held:
                        feedback.append(json.loads(json.dumps(c)))  # as delivered, before notes are marked sent
                        c["flagged_for_session"] = True
                        c["flagged_at"] = now
                        c["flagged_by"] = author
                        flagged_count += 1
                        flagged_ids.append(c.get("id"))
            delivery = self._compute_delivery()
            left_out = {"gone_ids": [], "unlisted_ids": []}
            if flagged_ids:
                # History merges this record with the Send's
                # round by send_id and lists the Send summary's lines.
                mine = self._reviewer_authors(author)
                lines, left_out = _sent_lines(send, held, _round_words(_push_answers(feedback, mine), feedback, mine), store, feedback)
                self._queue_feedback_delivery(delivery, feedback, author, send={**lines, **({"left_out": left_out} if any(left_out.values()) else {})})
                for items in store["anchors"].values():
                    for c in items:
                        if c.get("id") in flagged_ids:
                            commit(c, delivery["delivery_id"])
                            _mark_notes_sent(c, now, self._reviewer_authors(author))
                self._v2_save(store)
            else:
                delivery["delivery"] = "noop"
                self._empty_sends.add((send.get("send_id"), True))
        print(f"  POST /api/push-session → {flagged_count} comment(s), {delivery['delivery']}, monitors={delivery['monitor_count']}, by {author}", flush=True)
        self._respond(200, json.dumps({
            "ok": True,
            **delivery,
            "flagged_count": flagged_count,
            "comment_ids": flagged_ids,
            "held_ids": sorted(held),
            **left_out, **({"receipt": lines["receipt"]} if flagged_ids and "receipt" in lines else {}),
        }, ensure_ascii=False).encode(), "application/json")
        if flagged_ids:
            self._wake_feedback_owner()

    def _v2_post_push_single(self, comment_id: str, parsed):
        """Flag a single comment with flagged_for_session=true."""
        author = self._author(parsed)
        with _locked_store(self.artifact_dir):
            store = self._v2_load()
            found = None
            for anchor_id, items in store.get("anchors", {}).items():
                for c in items:
                    if c.get("id") == comment_id:
                        decision = c.get("decision") or {}
                        if human(c.get("author")) and c.get("author") not in self._reviewer_authors(author) and not c.get("flagged_for_session"):
                            return self._respond(403, b'{"error":"another reviewer owns this unsent comment"}')
                        if decision.get("round_pending") and decision.get("by") not in self._reviewer_authors(author):
                            return self._respond(403, b'{"error":"another reviewer owns the pending answer"}')
                        c["flagged_for_session"] = True
                        c["flagged_at"] = _now_iso()
                        c["flagged_by"] = author
                        # v2.19 "Send now": a deferred verdict pushed on its
                        # own leaves the pending round.
                        committing_decision = bool(decision.get("round_pending"))
                        copies = _unanswered_copies(store, c, self._version_order())
                        if isinstance(c.get("decision"), dict):
                            c["decision"].pop("round_pending", None)
                        found = (anchor_id, c)
                        break
                if found:
                    break
            if not found:
                self._respond(404, b'{"error":"not found"}')
                return
            from .approval_catalog import promote
            if committing_decision:
                promote(self.artifact_dir, store, found[1])
            delivery = self._compute_delivery()
            self._queue_feedback_delivery(delivery, [found[1]], author, anchor_id=found[0])
            commit(found[1], delivery["delivery_id"])
            _mark_notes_sent(found[1], found[1]["flagged_at"], self._reviewer_authors(author))
            for later in copies:
                _share_answer(found[1], later)
            self._v2_save(store)
        print(f"  POST /api/comments/{comment_id}/push → {delivery['delivery']}, monitors={delivery['monitor_count']}, by {author}", flush=True)
        self._respond(200, json.dumps({
            "ok": True,
            **delivery,
            "flagged_count": 1,
            "comment_ids": [comment_id],
        }, ensure_ascii=False).encode(), "application/json")
        self._wake_feedback_owner()

    def _sent_already(self, send: dict, authors: set[str], pushed: bool) -> dict | None:
        """What an earlier try of this very Send (its send_id) did: a page that got no answer asks again, and one Send goes
        once. `pushed`: older pages send a round and a push under one id, so each looks for its own."""
        sent = next((r for r in reversed(_receipts(self.artifact_dir / "rounds.ndjson")) if send.get("send_id")
                     and r.get("send_id") == send["send_id"] and r.get("by") in authors and bool(r.get("pushed")) == pushed), None)
        if not sent and send.get("send_id") and (send["send_id"], pushed) in self._empty_sends:
            sent = {"id": None, "delivery": "noop"}
        if not sent:
            return None
        ids = list(dict.fromkeys(a["comment_id"] for a in sent.get("answers") or []))
        return {"ok": True, **self._compute_delivery(), "delivery": sent.get("delivery"), "delivery_id": sent["id"],
                "comment_ids": ids, "comment_count": len(ids), "flagged_count": len(ids), "edit_count": len(sent.get("edits") or []),
                "gone_ids": [], "unlisted_ids": [], **(sent.get("left_out") or {}), **({"receipt": sent["receipt"]} if "receipt" in sent else {})}

    def _queue_feedback_delivery(self, delivery, comments, author, send=None, **extra):
        """Explicit Send feedback uses the same durable owner outbox as Finish review."""
        from .consolidate import refuse_if_moved
        refuse_if_moved(self.artifact_dir)  # nothing reaches the bus from a frozen page
        owner = self._read_meta().get("owner") or {}
        fingerprint = {"comments": [{key: value for key, value in c.items()
                                     if key not in ("flagged_at", "flagged_by", "flagged_for_session")}
                                    for c in comments], "author": author, "owner": owner.get("owner_session")}
        delivery["delivery_id"] = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()[:24]
        comment_ids = [c["id"] for c in comments]
        _bus_append(self.bus_dir, self.slug, {
            "event": "round_submitted", "by": author, "round_id": delivery["delivery_id"],
            "comment_ids": comment_ids, "answers": _push_answers(comments, self._reviewer_authors(author)),
        })
        from .delivery import outbox_lock
        # Under the outbox lock, so a resumed owner's re-arm wake-up sees this Send (agent-annotate-dlj).
        with outbox_lock(_monitor_project(self.bus_dir), self.slug):
            _bus_append(self.bus_dir, self.slug, {
                "event": "session_push", **delivery, "round": True, "automatic_delivery": True,
                "owner_session": owner.get("owner_session"), "owner_target": owner.get("target"),
                "comment_count": len(comment_ids), "comment_ids": comment_ids, "author": author, **extra,
            })
        from .review_history import save_round
        save_round(self.artifact_dir, {"id": delivery["delivery_id"], "ts": _now_iso(), "by": author,
                                      "version": self._read_meta().get("current"), "note": None,
                                      "answers": _push_answers(comments, self._reviewer_authors(author)), "edits": [], "snapshot": True,
                                      "delivery": delivery["delivery"], "pushed": True, **(send or {})})

    def _wake_feedback_owner(self):
        def wake():
            from .delivery import dispatch_record
            try:
                if record := self._registered_record():
                    dispatch_record(record, _monitor_project(self.bus_dir), self.slug)
            except (OSError, ValueError, TimeoutError) as exc:
                print(f"WARN: automatic delivery: {exc}", flush=True)
        threading.Thread(target=wake, daemon=True).start()

    # `comment` is the free-text answer path; a reviewer's reply on an
    # unanswered card is recorded as one (see _v2_post_reply).
    _DECISION_VERDICTS = ("accept", "reject", "changes", "comment", "select")
    # The advertised set: what a current chrome should render as buttons.
    # "select" is not a button — it is what a click on an option with a
    # custom id posts. A chrome that does not find it here posts `comment`
    # for those clicks, as it did before D3.
    _DECISION_VERDICTS_OFFERED = ("accept", "reject", "changes", "comment", "select")
    # Every verdict answers the card. `comment` is the free-text answer.
    _DECISION_ANSWERS = ("accept", "reject", "changes", "comment", "select")
    # Both text verdicts leave the card open: the agent still owes an answer.
    _DECISION_STATUS_MAP = {"accept": "user_confirmed", "reject": "open",
                            "changes": "open", "comment": "open",
                            "select": "open"}
    _DECISION_REPLY_TEXT = {"accept": "✓ Accepted", "reject": "✗ Rejected"}
    # Verdicts whose reply text IS the reviewer's note (so the note is
    # mandatory). "changes" prefixes it; "comment" never did.
    _DECISION_TEXT_VERDICTS = ("changes", "comment", "select")
    _DECISION_CHANGES_PREFIX = "↻ Changes requested: "
    # D3: the in-thread reply a comment verdict writes. Pre-D3 it was the
    # bare note, indistinguishable from an ordinary reply — the very thing
    # that made these remarks easy to miss.
    _DECISION_COMMENT_PREFIX = "💬 Answer in words: "
    # D3: the reviewer picked one of the card's own options. `text` is the
    # option's label, plus any note after a blank line.
    _DECISION_SELECT_PREFIX = "☑ Selected: "
    # Prior-verdict label used in revision reply text ("was ✗ Rejected"). Kept
    # distinct from _DECISION_REPLY_TEXT (which has no text-verdict entry)
    # since a revision's PRIOR verdict can be any of the four.
    _DECISION_PRIOR_LABEL = {"accept": "✓ Accepted", "reject": "✗ Rejected",
                             "changes": "↻ Changes requested", "comment": "Answered in words",
                             "select": "☑ Selected"}

    @classmethod
    def _is_answered(cls, decision) -> bool:
        """True when this decision answers its card."""
        return bool(isinstance(decision, dict)
                    and decision.get("verdict") in cls._DECISION_ANSWERS)

    def _v2_post_decision(self, comment_id: str, parsed):
        """Resolve a decision_request: accept / reject / changes, or a
        free-text answer (`comment`).

        Sets c["decision"], appends a thread reply so the agent sees the
        verdict in-thread, transitions status, and performs the same
        monitor-lease/push mechanics as a single-comment push (the reviewer
        never has to hit a separate "Push to session" button for this).

        REVISION (user-reported incident: clicked Reject by mistake with no
        way to reverse it): if the comment already carries a c["decision"]
        when this fires, that prior decision is archived to
        c["decision_history"] before being overwritten, and the reply text
        plus both bus events explicitly mark the correction (revised=True,
        prior_verdict=<old verdict>) so an agent watching the bus sees an
        explicit reversal, not an ordinary first vote. A comment's FIRST
        decision (the common case) is completely unaffected by this branch —
        behavior there is byte-identical to before.
        """
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            self._respond(400, f'{{"error":"invalid json: {exc}"}}'.encode())
            return
        if not isinstance(payload, dict):
            self._respond(400, b'{"error":"expected object"}')
            return

        verdict = payload.get("verdict")
        if verdict not in self._DECISION_VERDICTS:
            self._respond(400, b'{"error":"invalid verdict"}')
            return
        text = (payload.get("text") or "").strip() or None
        if verdict in self._DECISION_TEXT_VERDICTS and not text:
            self._respond(
                400,
                json.dumps({"error": f"text required for {verdict} verdict"}).encode())
            return
        # v2.19 round mode: the chrome batches verdicts into a review round.
        # Everything below is identical except that NO session_push fires;
        # the verdict is parked with decision.round_pending=true until
        # POST /api/rounds/submit (one push for the whole round) or a
        # per-card POST /api/comments/<id>/push ("Send now").
        defer_push = human(self._author(parsed)) or bool(payload.get("defer_push"))

        identity = self._identity()
        author = identity["email"] or "anonymous"

        with self._store_response() as defer:
            store = self._v2_load()
            found = None
            for anchor_id, items in store.get("anchors", {}).items():
                for c in items:
                    if c.get("id") == comment_id:
                        found = (anchor_id, c)
                        break
                if found:
                    break
            if not found:
                return defer(404, b'{"error":"not found"}')
            anchor_id, c = found
            now = _now_iso()
            old_status = c.get("status")
            typed = _typed(payload, author)
            chosen = (verdict, payload.get("option_id") if isinstance(payload.get("option_id"), str) else None)
            again = _same_unsent_answer(c, author, chosen, text, not typed)
            if again and typed and not _holds(c["decision"], typed, author):  # from another tab: its words are here too
                c["decision"]["typed"] = [*_ids_of(c["decision"]), *typed]
                self._v2_save(store)
            if again or any(_holds(t, typed, author) and (t.get("verdict", "comment"), t.get("option_id")) == chosen for t in _texts(c)):
                return defer(200, json.dumps({**c, "delivery": "noop", "delivery_id": None, "monitor_count": 0, "monitor_owner": None}).encode())
            if _buried(c, typed):
                return defer(200, json.dumps({**c, "delivery": "noop", "delivery_id": None, "monitor_count": 0, "monitor_owner": None}).encode())
            if payload.get("again") is True and _overtaken(payload, *_newer_answers(store, c, self._version_order())):
                gone = isinstance(c.get("decision"), dict) and c["decision"].get("discarded")
                return defer(409, json.dumps({"error": "the answer was discarded somewhere else" if gone else "it was answered somewhere else since",
                                              "card": c}, ensure_ascii=False).encode())
            if why := _finished_since(payload, store, c, self._version_order()):
                return defer(409, json.dumps({"error": why, "card": c, "finished": True}, ensure_ascii=False).encode())

            remember(c, author)
            # em5q: words on a withdrawn question are a note; #40100: unless they replace its unsent answer
            if (c.get("withdrawn") and verdict == "comment" and human(author)
                    and not (c.get("decision") or {}).get("round_pending")):
                if typed or not _same_unsent_note(c, author, text):
                    c.setdefault("replies", []).append({"author": author, "author_email": identity["email"], "text": text,
                                                        "author_name": identity["name"], "ts": now, "sent_at": None, **({"typed": typed} if typed else {})})
                    self._v2_save(store)
                return defer(200, json.dumps({**c, "delivery": "deferred", "monitor_count": 0, "monitor_owner": None,
                                              "delivery_id": None}).encode())
            prior_decision = c.get("decision")
            if (isinstance(prior_decision, dict) and prior_decision.get("round_pending")
                    and prior_decision.get("by") not in self._reviewer_authors(author)):
                return defer(403, b'{"error":"another reviewer owns the pending answer"}')
            from .approval_catalog import bind_evidence, persist_evidence, promote
            evidence = bind_evidence(self.artifact_dir, store, c, payload.get("evidence"))
            prior_evidence = (prior_decision or {}).get("evidence") or {}
            incoming_revision = evidence.get("view_revision") or (
                payload.get("evidence", {}).get("revision") if isinstance(payload.get("evidence"), dict) else None)
            if (verdict in {"accept", "select"} and prior_decision
                    and not prior_decision.get("round_pending") and not prior_decision.get("discarded")
                    and prior_decision.get("by") == author
                    and prior_decision.get("verdict") == verdict and prior_decision.get("text") == text
                    and prior_decision.get("option_id") == payload.get("option_id")
                    and prior_evidence.get("view_revision") == incoming_revision
                    and prior_evidence.get("request") == evidence.get("request")
                    and prior_evidence.get("version") == evidence.get("version")):
                return defer(200, json.dumps({**c, "delivery": "noop", "delivery_id": None,
                    "monitor_count": 0, "monitor_owner": None}).encode())
            # One he discarded never went out: the new answer is no correction of it, and does not name it.
            is_revision = prior_decision is not None and not prior_decision.get("discarded")
            if prior_decision is not None:
                c.setdefault("decision_history", []).append(prior_decision)

            latency_s = _decision_latency_s(c, now)
            c.pop("answer_later", None)
            c["decision"] = {"id": uuid.uuid4().hex, "verdict": verdict, "text": text, "ts": now, "by": author,
                             **({"typed": typed} if typed else {})}
            c["decision"]["catalog_eligible"] = identity["authenticated"]
            c["decision"]["evidence"] = evidence
            if (identity["authenticated"] and verdict in {"accept", "select"}
                    and True in ((c.get("decision_request") or {}).get("catalog"), (c.get("decision_request") or {}).get("keep_evidence"))
                    and c.get("category", "review") == "review"):
                persist_evidence(self.artifact_dir, c, evidence)
            if isinstance(payload.get("option_id"), str):
                c["decision"]["option_id"] = payload["option_id"]
            if latency_s is not None:
                c["decision"]["latency_s"] = latency_s
            if defer_push:
                c["decision"]["round_pending"] = True
                _give_up_unsent(store, c, self._reviewer_authors(author), self._version_order())
            else:
                promote(self.artifact_dir, store, c)

            if verdict == "changes":
                reply_text = self._DECISION_CHANGES_PREFIX + text
            elif verdict == "comment":
                reply_text = self._DECISION_COMMENT_PREFIX + text
            elif verdict == "select":
                reply_text = self._DECISION_SELECT_PREFIX + text
            else:
                reply_text = self._DECISION_REPLY_TEXT[verdict]
                if text:
                    reply_text = reply_text + "\n\n" + text
            if is_revision:
                prior_label = self._DECISION_PRIOR_LABEL.get(
                    prior_decision.get("verdict"), prior_decision.get("verdict"))
                # UI-15: a changed option names the option it replaces.
                prior_option = str(prior_decision.get("text") or "").split("\n", 1)[0]
                prior_option = re.sub(r"^Selected:\s*", "", prior_option).strip()
                if prior_decision.get("verdict") == "select" and prior_option:
                    prior_label = "☑ " + prior_option
                if verdict in self._DECISION_TEXT_VERDICTS:
                    reply_text = reply_text + "\n\n(revised verdict; was " + prior_label + ")"
                else:
                    reply_text = "↺ Changed to " + reply_text + " (was " + prior_label + ")"
            c.setdefault("replies", []).append({
                "author": author,
                "author_email": identity["email"],
                "author_name": identity["name"] or (payload.get("author_name") if identity["authenticated"] else None),
                "text": reply_text,
                "ts": now,
                **({"sent_at": None} if defer_push else {"sent_at": now}),
            })

            c["status"] = self._DECISION_STATUS_MAP[verdict]
            # A deferred answer is not sent yet: marking the card sent here
            # made notes added before it look sent, and the round skipped them.
            if not defer_push:
                _mark_notes_sent(c, now, self._reviewer_authors(author))
                c["flagged_for_session"] = True
                c["flagged_at"] = now
                c["flagged_by"] = author
            self._v2_save(store)

        revision_bus_fields = (
            {"revised": True, "prior_verdict": prior_decision.get("verdict")}
            if is_revision else {}
        )
        _bus_append(self.bus_dir, self.slug, {
            "event": "comment_updated",
            "comment_id": comment_id,
            "anchor_id": anchor_id,
            "old_status": old_status,
            "new_status": c.get("status"),
            "author": author,
            "decision": verdict,
            **({"latency_s": latency_s} if latency_s is not None else {}),
            **({"deferred": True} if defer_push else {}),
            **revision_bus_fields,
        })
        if defer_push:
            delivery = {"delivery": "deferred", "monitor_count": 0, "monitor_owner": None, "delivery_id": None}
        else:
            delivery = self._compute_delivery()
            _bus_append(self.bus_dir, self.slug, {
                "event": "session_push",
                **delivery,
                "comment_count": 1,
                "comment_ids": [comment_id],
                "anchor_id": anchor_id,
                "author": author,
                "decision": verdict,
                **revision_bus_fields,
            })
        revision_log_suffix = f" (revised, was {prior_decision.get('verdict')})" if is_revision else ""
        deferred_suffix = " [deferred: round pending]" if defer_push else ""
        print(f"  POST /api/comments/{comment_id}/decision → verdict={verdict} by {author}{revision_log_suffix}{deferred_suffix}", flush=True)
        resp = dict(c)
        resp.update(delivery)
        self._respond(200, json.dumps(resp, ensure_ascii=False).encode(), "application/json")

    # ── v2.19: review rounds ─────────────────────────────────────────
    def _v2_post_rounds_submit(self, parsed):
        """Commit one completed review round before clearing pending answers.

        The fsynced bus is the durable outbox. A retry mints the same delivery
        ID until the pending flags are saved, preventing repeated input.
        """
        from .approval_catalog import promote
        from .categories import comment_category, validate_send
        from .copy_state import load_copy, submit_revisions
        # As on main: an empty body is an empty round request, and fields
        # this server does not know are ignored (older clients and scripts).
        payload = {}
        if self.headers.get("Content-Length", "0") not in ("", "0"):
            payload = self._bounded_json_body()
            if payload is None:
                return
        if not isinstance(payload.get("note", ""), (str, type(None))):
            return self._respond(400, b'{"error":"invalid round fields"}')
        try:
            send = validate_send(payload)
        except ValueError as exc:
            return self._respond(400, json.dumps({"error": str(exc)}).encode())
        note = str(payload.get("note") or "").strip() or None
        held = _held_ids(payload)
        if held is None:
            return self._respond(400, b'{"error":"held must be a list of comment ids"}')
        author = self._author(parsed)
        reviewer_authors = self._reviewer_authors(author)
        with self._store_response() as defer:
            if self._refuse_moved_write("/api/rounds/submit", respond=defer):  # see push-session
                return
            store = self._v2_load()
            held = _hold_copies(store, held)
            now = _now_iso()
            # A persisted round is the receipt if a process died between the
            # copy/comment writes. Clear only its exact activities on retry.
            receipts = _receipts(self.artifact_dir / "rounds.ndjson")
            submitted_answers = {(a.get("comment_id"), a.get("by"), a.get("ts"), a.get("verdict"), a.get("decision_id")): (r.get("ts"), r.get("id"))
                                 for r in receipts for a in r.get("answers", []) if a.get("ts")}
            submitted_edits = {e.get("revision_id") for r in receipts for e in r.get("edits", [])
                               if e.get("by") in reviewer_authors}
            # A copy.json that does not validate holds back only Library
            # edits; Review, Findings and Plans still go out, and the reply says so.
            library_skipped = None
            try:
                if submitted_edits:
                    submit_revisions(self.artifact_dir, submitted_edits, reviewer_authors)
                library_blocks = load_copy(self.artifact_dir)["blocks"]
            except (OSError, ValueError) as exc:
                library_skipped = f"Library edits not sent: copy.json is invalid ({exc})"
                library_blocks = []
            skipped = {"library_skipped": library_skipped} if library_skipped else {}
            recovered = False
            for items in store.get("anchors", {}).values():
                for c in items:
                    d = c.get("decision") if isinstance(c.get("decision"), dict) else {}
                    if (d.get("round_pending") and d.get("by") in reviewer_authors
                            and (c["id"], d.get("by"), d.get("ts"), d.get("verdict"), d.get("id")) in submitted_answers):
                        sent_at, delivery_id = submitted_answers[(c["id"], d.get("by"), d.get("ts"), d.get("verdict"), d.get("id"))]
                        copies = _unanswered_copies(store, c, self._version_order())
                        commit(c, delivery_id)
                        d.pop("round_pending", None)
                        promote(self.artifact_dir, store, c)
                        _mark_notes_sent(c, sent_at, reviewer_authors)
                        c.update(flagged_for_session=True, flagged_at=sent_at, flagged_by=author)
                        for later in copies:
                            _share_answer(c, later)
                        recovered = True
                    reopen = (c.get("reopened") or [{}])[-1]
                    if (c.get("round_pending") and reopen.get("by") in reviewer_authors
                            and (c["id"], reopen.get("by"), reopen.get("ts"), "reopen", None) in submitted_answers):
                        sent_at, delivery_id = submitted_answers[(c["id"], reopen.get("by"), reopen.get("ts"), "reopen", None)]
                        commit(c, delivery_id)
                        c.pop("round_pending", None)
                        c.update(flagged_for_session=True, flagged_at=sent_at, flagged_by=author)
                        recovered = True
            if recovered:
                self._v2_save(store)
                # The recovery checkpoint returned this object to the cache.
                # Reclaim it before edits that a later validation may abort.
                store = self._v2_load()
            later, late = _after_press(payload, store, reviewer_authors), _written_after(payload)
            held |= later
            if again := self._sent_already(send, reviewer_authors, False):
                return defer(200, json.dumps({**again, "held_ids": sorted(held), **skipped}).encode())
            pending = []
            reopens = []
            # status: "approved" is the reviewer's approval of base_revision as
            # is (the block's current revision now); "proposed" is an edit.
            edits = [{"category": "library", "block_id": block["id"], "revision_id": revision["id"],
                      "title": block["title"], "delta": revision["delta"], "base_revision": revision.get("base_revision"),
                      "status": revision["status"], "by": revision["author"]["id"], "ts": revision["created_at"]}
                     for block in library_blocks for revision in block["revisions"]
                     if revision.get("round_pending") and revision["author"]["id"] in reviewer_authors
                     and not late("revision|" + revision["id"], revision["created_at"])]
            cleared_archived = False
            verdict_counts = {v: 0 for v in self._DECISION_VERDICTS}
            undecided_ids = []
            for items in store.get("anchors", {}).values():
                for c in items:
                    decision = c.get("decision")
                    if c.get("status") == "archived":
                        if isinstance(decision, dict) and decision.get("by") in reviewer_authors and decision.get("round_pending"):
                            decision.pop("round_pending", None)
                            cleared_archived = True
                        continue
                    # A resolved card is no longer asked, but the reviewer's
                    # unsent pick on it still goes out.
                    if (c.get("decision_request") and not self._is_answered(answer_of(c))
                            and c.get("status") not in ("addressed_by_agent", "resolved_in_version")
                            and not _is_set_aside(c)):
                        undecided_ids.append(c.get("id"))
                    if (isinstance(decision, dict) and decision.get("round_pending") and decision.get("by") in reviewer_authors
                            and c.get("id") not in held):
                        pending.append(c)
                        if decision.get("verdict") in verdict_counts:
                            verdict_counts[decision["verdict"]] += 1
                    if c.get("round_pending") and c.get("reopened") and c["reopened"][-1].get("by") in reviewer_authors and c["id"] not in held:
                        reopens.append(c)
            comment_ids = list(dict.fromkeys(c["id"] for c in pending + reopens))
            # An answer sent on an older copy also answers its newer copy (below).
            order = self._version_order()
            sharing = {c["id"]: _unanswered_copies(store, c, order) for c in pending}
            shared_ids = {other["id"] for copies in sharing.values() for other in copies}
            undecided_ids = [i for i in undecided_ids if i not in shared_ids]
            # Open comments with new activity (general feedback, replies) go
            # out with the round: one Send is one prompt to the owner, not a
            # round prompt followed by a push prompt (Chang, 2026-10-10). The
            # chrome skips its push when it sends a round, so they go even
            # when nothing else is pending here.
            pushed = [c for items in store.get("anchors", {}).values() for c in items
                      if _comment_needs_push(c, reviewer_authors) and c["id"] not in comment_ids and c["id"] not in held]
            comment_ids += [c["id"] for c in pushed]
            if not comment_ids and not edits and not note:
                if cleared_archived:
                    self._v2_save(store)
                self._empty_sends.add((send.get("send_id"), False))
                return defer(200, json.dumps({"ok": True, "delivery": "noop", "comment_count": 0,
                                              "comment_ids": [], "verdict_counts": verdict_counts,
                                              "undecided_count": len(undecided_ids),
                                              "edits": [], "edit_count": 0,
                                              "undecided_ids": undecided_ids, "held_ids": sorted(held), **skipped}).encode())
            owner = self._read_meta().get("owner") or {}
            version = payload.get("version") or self._read_meta().get("current")
            if version and (not isinstance(version, str) or not _VERSION_ID.fullmatch(version)
                            or version not in {h.get("version") for h in self._read_meta().get("history", [])}):
                return defer(400, b'{"error":"unknown review version"}')
            fingerprint = {"answers": [(c["id"], c["decision"]) for c in pending],
                           "edits": edits, "reopens": [(c["id"], c["reopened"][-1]) for c in reopens],
                           "pushed": [{k: v for k, v in c.items() if k not in ("flagged_at", "flagged_by", "flagged_for_session")}
                                      for c in pushed],
                           "note": note, "owner": owner.get("owner_session"),
                           "version": version}
            delivery = self._compute_delivery()
            delivery["delivery_id"] = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()[:24]
            event = {"comment_ids": comment_ids, "verdict_counts": verdict_counts,
                     "undecided_ids": undecided_ids, "note": note, "edits": edits, "edit_count": len(edits), **self._session_fields()}
            answers = [{"comment_id": c["id"], "number": c.get("number"),
                        "decision_id": c["decision"].get("id"),
                        "category": comment_category(c),
                        "prompt": (c.get("decision_request") or {}).get("prompt", c.get("text", "")),
                        "verdict": c["decision"]["verdict"],
                        # Notes added on the card after its answer go with it.
                        "text": "\n\n".join([c["decision"].get("text") or ""] + _unsent_notes(c, reviewer_authors)).strip(),
                        **({"notes": _unsent_notes(c, reviewer_authors)} if _unsent_notes(c, reviewer_authors) else {}),
                        "by": c["decision"].get("by"), "ts": c["decision"].get("ts"),
                        "evidence": c["decision"].get("evidence")} for c in pending]
            def unsent_reopen_text(c):
                # A reopen, an agent re-fix, then another reopen before Send:
                # every reopen since the last delivered one goes out.
                texts = []
                for entry in reversed(c["reopened"]):
                    if (c["id"], entry.get("by"), entry.get("ts"), "reopen", None) in submitted_answers:
                        break
                    if entry.get("by") in reviewer_authors:
                        texts.insert(0, entry.get("text", ""))
                return "\n\n".join(texts)
            answers += [{"comment_id": c["id"], "number": c.get("number"), "category": "findings",
                         "prompt": (c.get("finding") or {}).get("title", c.get("text", "")),
                         "verdict": "reopen", "text": unsent_reopen_text(c),
                         "by": c["reopened"][-1]["by"], "ts": c["reopened"][-1]["ts"]} for c in reopens]
            answers += _push_answers(pushed, reviewer_authors)
            lines, left_out = _sent_lines(send, held, _round_words(answers, pending + reopens + pushed, reviewer_authors), store, pending + reopens + pushed, edits)
            _bus_append(self.bus_dir, self.slug, {"event": "round_submitted", "by": author,
                                                "round_id": delivery["delivery_id"], "version": version, "answers": answers, **event})
            from .delivery import outbox_lock
            # Under the outbox lock, so a resumed owner's re-arm wake-up sees this Send (agent-annotate-dlj).
            with outbox_lock(_monitor_project(self.bus_dir), self.slug):
                _bus_append(self.bus_dir, self.slug, {
                    "event": "session_push", **delivery, "round": True, "automatic_delivery": True,
                    "owner_session": owner.get("owner_session"), "owner_target": owner.get("target"),
                    "comment_count": len(comment_ids), "author": author, **event,
                })
            from .review_history import save_round
            save_round(self.artifact_dir, {"id": delivery["delivery_id"], "ts": now, "by": author,
                                          "version": version, "note": note, "answers": answers, "edits": edits, "snapshot": True,
                                          "delivery": delivery["delivery"], **lines, **({"left_out": left_out} if any(left_out.values()) else {})})
            for c in pending + reopens + pushed:
                commit(c, delivery["delivery_id"])
            for c in pending:
                c["decision"].pop("round_pending", None)
                promote(self.artifact_dir, store, c)
                _mark_notes_sent(c, now, self._reviewer_authors(author))
                c.update(flagged_for_session=True, flagged_at=now, flagged_by=author)
                for later in sharing[c["id"]]:
                    _share_answer(c, later)
            for c in reopens:
                c.pop("round_pending", None)
                c.update(flagged_for_session=True, flagged_at=now, flagged_by=author)
            for c in pushed:
                _mark_notes_sent(c, now, self._reviewer_authors(author))
                c.update(flagged_for_session=True, flagged_at=now, flagged_by=author)
            if edits:
                submit_revisions(self.artifact_dir, {edit["revision_id"] for edit in edits}, reviewer_authors)
            self._v2_save(store)

        self._respond(200, json.dumps({"ok": True, **delivery,
                                      "comment_count": len(comment_ids), **event,
                                      "undecided_count": len(undecided_ids), "held_ids": sorted(held), **left_out, **skipped,
                                      **({"receipt": lines["receipt"]} if "receipt" in lines else {})},  # what went: the page's number of this Send
                                     ensure_ascii=False).encode(), "application/json")
        self._wake_feedback_owner()

    def _v2_post_rounds_discard(self, parsed):
        """POST /api/rounds/discard — drop the round_pending flags WITHOUT
        pushing. The verdicts themselves stay recorded on their cards, marked
        `discarded_at`: no Send takes them, only a new answer goes out. Emits
        `round_discarded`, never a session_push."""
        from .copy_state import discard_revisions, load_copy
        author = self._author(parsed)
        reviewer_authors = self._reviewer_authors(author)
        with _locked_store(self.artifact_dir):
            # Unsent Library edits and approvals are drafts: Discard drops
            # them, first, so a Discard that cannot be applied changes nothing.
            try:
                load_copy(self.artifact_dir)
            except ValueError:
                revision_ids = []  # an invalid copy.json has nothing to discard
            else:
                try:
                    revision_ids = discard_revisions(self.artifact_dir, reviewer_authors)
                except ValueError as exc:
                    return self._respond(500, json.dumps({"error": f"Library edits could not be discarded: {exc}"}).encode())
            store = self._v2_load()
            comment_ids = []
            now = _now_iso()
            for anchor_id, items in store.get("anchors", {}).items():
                for c in items:
                    d = c.get("decision")
                    if (isinstance(d, dict) and d.get("round_pending") and d.get("by") in reviewer_authors
                            or _discarded_before(c, reviewer_authors)):
                        _discard_answer(c, reviewer_authors, now)
                        comment_ids.append(c.get("id"))
                        if c["decision"] is not d:
                            c["status"] = self._DECISION_STATUS_MAP.get(c["decision"].get("verdict"), c.get("status"))
                    # A pending reopen stays recorded on the finding, unsent.
                    if c.get("round_pending") and (c.get("reopened") or [{}])[-1].get("by") in reviewer_authors:
                        c.pop("round_pending", None)
                        comment_ids.append(c.get("id"))
            comment_ids = list(dict.fromkeys(comment_ids))
            if comment_ids:
                self._v2_save(store)
        _bus_append(self.bus_dir, self.slug, {
            "event": "round_discarded",
            "comment_ids": comment_ids,
            "revision_ids": revision_ids,
            "by": author,
            **self._session_fields(),
        })
        print(f"  POST /api/rounds/discard → {len(comment_ids)} pending flag(s) cleared, "
              f"{len(revision_ids)} edit(s) dropped by {author}", flush=True)
        self._respond(200, json.dumps({
            "ok": True, "comment_count": len(comment_ids), "comment_ids": comment_ids,
            "edit_count": len(revision_ids), "revision_ids": revision_ids,
        }).encode(), "application/json")

    def _version_order(self) -> dict:
        return {h.get("version"): i for i, h in enumerate(self._read_meta().get("history") or []) if isinstance(h, dict)}

    def _read_meta(self) -> dict:
        p = self._meta_path()
        if p.exists():
            try:
                meta = json.loads(p.read_text(encoding="utf-8"))
                record = self._registered_record()
                if record:
                    from .workspace import owner_data
                    if owner := owner_data(record):
                        meta["owner"] = owner
                return meta
            except Exception:
                return {}
        return {}

    def _registered_record(self) -> dict | None:
        try:
            state = json.loads((STATE_DIR / f"{_monitor_project(self.bus_dir)}.json").read_text())
            record = state.get("slugs", {}).get(self.slug)
            if (isinstance(record, dict) and Path(record.get("slug_dir") or "").resolve() == self.artifact_dir.resolve()
                    and record.get("port") == self.server.server_address[1]):
                return record
        except (OSError, ValueError, TypeError):
            pass
        return None

    def _project_payload(self) -> dict:
        # /api/poll asks both project and current.meta.json, which carries it too
        return _once(("project", str(self.artifact_dir)), self._take_project_payload)

    def _take_project_payload(self) -> dict:
        from .page_names import project_payload
        data = project_payload(self.artifact_dir)
        if "board" in data:
            data["board"].pop("dir", None)  # a local path; the page needs only the link
        record = self._registered_record()
        if record and self._identity()["authenticated"]:
            from .urls import page_url, redact_review_key
            from .workspace import workspace_tab_records
            links = {redact_review_key(page_url(child)): page_url(child)
                     for _, _, child in workspace_tab_records(record)}
            for tab in data.get("tabs", []):
                if tab.get("url") in links and links[tab["url"]]:
                    tab["url"] = links[tab["url"]]
        else:
            # Like the tabs: a related page's review key only for a signed-in reviewer.
            from .urls import redact_review_key
            for page in data.get("related_pages", []):
                page["url"] = redact_review_key(page["url"])
        return data

    @staticmethod
    def _check_browser_category(fields: dict, anchor_id: str, store: dict):
        """A reviewer files a comment into Library only on a copy: anchor and
        into Plans only on a plan document. Findings are agent-created: a
        reviewer's comment joins Findings only on an existing finding's anchor."""
        category = fields.get("category")
        if category == "library" and not anchor_id.startswith("copy:"):
            raise DecisionRequestError("Library comments belong on a copy: anchor", 403)
        if category == "plans" and "doc" not in fields:
            raise DecisionRequestError("Plans comments need a plan document", 403)
        if category == "findings" and not any(
                # `finding` metadata is written only by local (agent) callers.
                isinstance(c, dict) and c.get("category") == "findings" and c.get("finding")
                for c in (store.get("anchors") or {}).get(anchor_id, [])):
            raise DecisionRequestError("findings are agent-created; comment on an existing finding", 403)

    @staticmethod
    def _comment_category_fields(payload):
        from .categories import CATEGORIES, validate_plan_id
        result = {}
        if "category" in payload:
            if payload["category"] not in CATEGORIES:
                raise DecisionRequestError("invalid comment category")
            result["category"] = payload["category"]
        if "doc" in payload:
            doc = payload["doc"]
            try:
                if not isinstance(doc, str) or not doc.startswith("plan:"):
                    raise ValueError
                validate_plan_id(doc[5:])
            except ValueError as exc:
                raise DecisionRequestError("invalid plan document") from exc
            if result.get("category", "plans") != "plans":
                raise DecisionRequestError("plan documents require category plans")
            result.update(doc=doc, category="plans")
        if "finding" in payload:
            finding = payload["finding"]
            if (not isinstance(finding, dict) or set(finding) != {"set", "title"}
                    or not all(isinstance(v, str) and 0 < len(v) <= 200 for v in finding.values())):
                raise DecisionRequestError("finding needs set and title")
            try:
                validate_plan_id(finding["set"])
            except ValueError as exc:
                raise DecisionRequestError("invalid finding set") from exc
            if result.get("category", "findings") != "findings":
                raise DecisionRequestError("finding metadata requires category findings")
            result.update(finding=finding, category="findings")
        return result

    def _get_categories(self, extra_headers=None):
        from .categories import (
            CATEGORIES,
            _current_versions,
            category_counts,
            list_plans,
            load_categories,
            safe_path,
            tally,
        )
        from .cold import KEY, ordered
        from .copy_state import load_copy
        from .plan_topics import file_plans
        from .project_state import linked_pages
        try:
            with _locked_store(self.artifact_dir, write=False):
                author = self._warm_author() or self._author()
                agent = self._agent_reader()
                from .review_versions import visible_store
                raw = self._v2_load(read_only=True)  # the hot store: cold items are counted once per generation
                # uzd: ~60 plan metas and their topics took ~110 ms on FLD; they change only with these files
                # (of comments.json, list_plans reads approved_plans alone: the same for both readers).
                topics_stamp = _metadata_stamp(safe_path(self.artifact_dir, "plan-topics.json"))
                plans_key = (json.dumps(raw.get("approved_plans")), _plan_stamps(self.artifact_dir), topics_stamp)
                # uzd: everything but the linked pages, while this store snapshot and the files it reads are
                # unchanged (content hashes, as for the plans: a mapped edit can keep the stat). FLD ~60 ms.
                from .consolidate import ARCHIVE_MARKER, MARKER
                drafts, meta_stamp = _file_key(self.artifact_dir / ".review-drafts"), _metadata_stamp(self._meta_path())
                answer_key = (self._store_signature(), plans_key, agent, author, _metadata_stamp(PROJECTS_TOML), drafts, meta_stamp,
                              *(_metadata_stamp(safe_path(self.artifact_dir, name)) for name in (
                                  "read-state.json", "categories.json", "copy.json", MARKER, ARCHIVE_MARKER)))
                answered = type(self)._categories_answers.get(author, (None, None, None))
                if answered[0] == answer_key and answered[1] is raw:
                    result = dict(answered[2])
                else:
                    # Read-state writes replace the file atomically and may need the store lock.
                    read = self._reviewer_state(_load_read_state(self.artifact_dir), author)
                    meta = self._read_meta()
                    store = visible_store(self.artifact_dir, ordered(raw), meta)
                    rows = None
                    if agent:
                        store = store_view(store)  # fresh comment objects: no memo by id
                    else:
                        # uzd: per-comment counting work, kept while this snapshot (and so every id) is alive and unchanged.
                        signature = self._store_signature()
                        memo = type(self)._count_rows
                        if memo[0] != signature or memo[1] is not raw:
                            memo = type(self)._count_rows = (signature, raw, {})
                        rows = memo[2]
                    cached = type(self)._plans_listed
                    if cached[0] == plans_key:
                        plans, topics, plans_mark = cached[1]  # read-only below
                    else:
                        plans = list_plans(self.artifact_dir, store=store)
                        topics = file_plans(self.artifact_dir, plans)
                        plans_mark = hashlib.sha256(json.dumps([plans, topics]).encode()).hexdigest()[:16]
                        type(self)._plans_listed = (plans_key, (plans, topics, plans_mark))
                    versions = _current_versions(self.artifact_dir, plans)
                    tallies = [tally(store, versions, rows)]
                    if KEY in raw:
                        # uzd.10: a cold generation's items never change; only promoting one changes the summary's lists.
                        cold_key = (raw.index.gen, raw.index.digest, json.dumps(raw[KEY]["lists"]), drafts, meta_stamp,
                                    tuple(versions.items()))
                        hit = type(self)._cold_tallies.get(agent)
                        if not hit or hit[0] != cold_key:
                            hit = (cold_key, raw.index.memo(f"tally:{int(agent)}", hashlib.blake2b(repr(cold_key).encode()).hexdigest(),
                                                            lambda: self._cold_tally(raw, meta, versions, agent)))
                            type(self)._cold_tallies = {**type(self)._cold_tallies, agent: hit}
                        tallies.append(hit[1])
                    counts = category_counts(self.artifact_dir, author, read_state=read, submitted_only=agent,
                                             tallies=tallies)
                    category_data = load_categories(self.artifact_dir)
                    try:
                        library = load_copy(self.artifact_dir)
                    except ValueError as exc:
                        # The other tabs still count; Library reports the problem.
                        library = {"blocks": [], "error": f"copy.json is invalid ({exc})"}
                    present = set().union(*(t[2] for t in tallies))
                    available = {"review": True, "library": bool(library["blocks"]) or "library" in present,
                                 "findings": bool(category_data["findings_sets"]) or "findings" in present,
                                 "plans": any(p["section"] != "hidden" for p in plans) or "plans" in present}
                    result = {"categories": [{"id": c, "label": c.title(), "available": available[c], "counts": counts[c]} for c in CATEGORIES],
                              "findings_sets": category_data["findings_sets"], "plans": plans, "plan_topics": topics,
                              "plans_mark": plans_mark,
                              "library": {"groups": library.get("groups", []),
                                          **({"error": library["error"]} if "error" in library else {})}}
                    # One slot per reader, the last 8; replaced whole, so readers on other threads never see it change.
                    kept = [(who, entry) for who, entry in type(self)._categories_answers.items() if who != author][-7:]
                    type(self)._categories_answers = {**dict(kept), author: (answer_key, raw, dict(result))}  # read-only once stored
                record = self._registered_record()
                links = linked_pages(record) if record else []
            if not self._identity()["authenticated"]:
                # As in /api/project: another page's review key only for a signed-in reviewer.
                from .urls import redact_review_key
                for page in links:
                    page["url"] = redact_review_key(page["url"])
            result.update(linked_pages=links, read_only=self._moved() is not None)
            if f"plans={result['plans_mark']}" in urllib.parse.urlsplit(self.path).query.split("&"):
                # #40128: nearly all of the answer, and the page has them already (plansHeld in shell.js).
                del result["plans"], result["plan_topics"]
            body = json.dumps(result, ensure_ascii=False).encode()
        except (ValueError, OSError, LookupError, TypeError, AttributeError) as exc:
            # Unexpected page data is reported, never a dropped connection.
            return self._respond(400, json.dumps({"error": f"page data could not be read: {exc}"}).encode())
        return self._respond(200, body, cache_control="no-store", conditional=True, extra_headers=extra_headers)

    def _cold_tally(self, hot, meta, versions, agent) -> tuple:
        """categories.tally of the cold items comments.json still points at, as this reader sees them
        (JSON values, kept in the open record)."""
        from .categories import tally
        from .cold import live
        from .review_versions import visible_store
        whole = {"anchors": {}, "archived": {}}
        for area, aid, _, item in live(hot):
            whole[area].setdefault(aid, []).append(item)
        store = visible_store(self.artifact_dir, whole, meta)
        counts, maybe, present = tally(store_view(store) if agent else store, versions)
        return counts, maybe, sorted(present, key=str)

    def _bounded_json_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._respond(400, b'{"error":"invalid content length"}')
            return None
        if not 0 < length <= 256 * 1024:
            self._respond(413, b'{"error":"body exceeds limit"}')
            return None
        try:
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("expected object")
            return payload
        except (ValueError, UnicodeError) as exc:
            self._respond(400, json.dumps({"error": str(exc)}).encode())
            return None

    def _post_finding_reopen(self, comment_id):
        from .categories import reopen_finding
        payload = self._bounded_json_body()
        if payload is None:
            return
        if set(payload) != {"text"}:
            return self._respond(400, b'{"error":"text required"}')
        author = self._author()
        if not author or author == "anonymous" or author.startswith("agent:"):
            return self._respond(403, b'{"error":"reviewer identity required"}')
        try:
            comment = reopen_finding(self.artifact_dir, comment_id, by=author, text=payload["text"])
            _bus_append(self.bus_dir, self.slug, {"event": "finding_reopened", "comment_id": comment_id,
                                                 "by": author, "deferred": True})
            return self._respond(200, json.dumps(comment).encode())
        except PermissionError as exc:
            return self._respond(403, json.dumps({"error": str(exc)}).encode())
        except KeyError:
            return self._respond(404, b'{"error":"finding not found"}')
        except ValueError as exc:
            return self._respond(400, json.dumps({"error": str(exc)}).encode())

    def _post_copy_proposal(self, block_id: str, *, restore=False, approve=False):
        from .copy_state import StaleRevisionError, add_browser_revision, approve_revision, restore_revision
        payload = self._bounded_json_body()
        if payload is None:
            return
        try:
            expected = {"revision_id", "request_id"} if restore or approve else {"delta", "base_revision", "request_id"}
            # Restore may name the latest revision the browser saw (UI-3).
            if set(payload) != expected and not (restore and set(payload) == expected | {"base_revision"}):
                raise ValueError("invalid copy revision fields")
            identity = self._identity()
            if not identity["email"] or identity["email"].startswith("agent:"):
                return self._respond(403, b'{"error":"reviewer identity required"}')
            author = {"id": identity["email"], "name": identity.get("name")}
            with _locked_store(self.artifact_dir):
                if approve:
                    # Approve the latest revision as is; it goes out with Send.
                    document = approve_revision(self.artifact_dir, block_id, payload["revision_id"], author,
                                                request_id=payload["request_id"])
                elif restore:
                    document = restore_revision(self.artifact_dir, block_id, payload["revision_id"], author,
                                                request_id=payload["request_id"],
                                                base_revision=payload.get("base_revision"))
                else:
                    document = add_browser_revision(self.artifact_dir, block_id, payload["delta"], author,
                                                    base_revision=payload["base_revision"], request_id=payload["request_id"])
            body = json.dumps(document, ensure_ascii=False).encode()
        except StaleRevisionError as exc:
            self._respond(409, json.dumps({"error": str(exc)}).encode())
        except (ValueError, TypeError) as exc:
            code = 403 if "different proposal" in str(exc) else 400
            self._respond(code, json.dumps({"error": str(exc)}).encode())
        except KeyError:
            self._respond(404, b'{"error":"copy block or revision not found"}')
        except OSError:
            self._respond(500, b'{"error":"copy proposal could not be saved; retry with the same request id"}')
        else:
            self._respond(200, body, cache_control="no-store")

    def _post_plan_topics(self):
        """The reviewer's Move to…, rename or merge of a Plans topic (plan_topics.change)."""
        from .categories import list_plans
        from .plan_topics import change
        payload = self._bounded_json_body()
        if payload is None:
            return
        identity = self._identity()
        if not identity["email"] or identity["email"].startswith("agent:"):
            return self._respond(403, b'{"error":"reviewer identity required"}')
        try:
            with _locked_store(self.artifact_dir, write=False):
                config = change(self.artifact_dir, list_plans(self.artifact_dir, store=self._v2_load(read_only=True)), payload)
            body = json.dumps(config, ensure_ascii=False).encode()
        except KeyError as exc:
            self._respond(404, json.dumps({"error": f"unknown plan or topic: {exc.args[0]}"}).encode())
        except (ValueError, TypeError) as exc:
            self._respond(400, json.dumps({"error": str(exc)}).encode())
        except OSError:
            self._respond(500, b'{"error":"topics could not be saved; retry"}')
        else:
            self._respond(200, body, cache_control="no-store")

    # ── Seen / last-visit tracking ────────────────────────────────────
    def _v2_get_seen(self, parsed):
        """Return the requesting author's last_seen record: per-version
        {ts, whole_hash}. Shell diffs this against the
        current content stamps (from current.meta.json content_stamps) to
        decide which tabs get an ↑NEW indicator.
        """
        author = self._author(parsed)
        with _SEEN_LOCK:
            data = _load_seen(self.artifact_dir)
        record = self._reviewer_state(data, author)
        self._respond(200, json.dumps({"author": author, "seen": record}, ensure_ascii=False).encode(), "application/json")

    def _v2_get_identity(self, parsed):
        identity = self._identity()
        identity["reviewer_authors"] = sorted(self._reviewer_authors(identity["email"] or "anonymous"))
        self._respond(200, json.dumps(identity, ensure_ascii=False).encode(), "application/json")

    def _reviewer_authors(self, author: str) -> set[str]:
        """Operator-declared account aliases preserve legacy draft authors."""
        authors = {author}
        try:
            config = _projects_config()
            section = {**config.get("defaults", {}), **config.get(_monitor_project(self.bus_dir), {})}
            aliases = section.get("reviewer_aliases", {}).get(author, [])
            if isinstance(aliases, list) and len(aliases) <= 20:
                authors.update(value for value in aliases if isinstance(value, str) and 0 < len(value) <= 320)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        return authors

    def _reviewer_state(self, data: dict, author: str) -> dict:
        merged = {}
        for alias in sorted(self._reviewer_authors(author)):
            record = data.get(_author_key(alias), {})
            if not isinstance(record, dict):
                continue
            for key, value in record.items():
                if isinstance(value, dict) and str(value.get("ts") or "") >= str(merged.get(key, {}).get("ts") or ""):
                    merged[key] = value
        return merged

    def _v2_get_share_link(self):
        if not self._is_funnel_origin() or not self._identity()["authenticated"]:
            return self._respond(403, b'{"error":"review access required"}')
        from .urls import page_url
        state = json.loads((STATE_DIR / f"{_monitor_project(self.bus_dir)}.json").read_text())
        url = page_url(state["slugs"][self.slug])
        self._respond(200, json.dumps({"url": url}).encode(), cache_control="no-store")

    def _v2_get_session_monitor(self, parsed):
        monitors = _active_monitor_leases(self.bus_dir, self.slug)
        monitor_count = len(monitors)
        self._respond(200, json.dumps({
            "active": monitor_count > 0,
            "monitor_count": monitor_count,
            "delivery": "active_monitor" if monitor_count else "queued",
            "owner": _public_monitor_owner(monitors[0] if monitors else None),
        }, ensure_ascii=False).encode(), "application/json")

    def _v2_get_read_state(self, parsed):
        """Return the requesting author's per-comment read records:
        {comment_id: {ts, sig}}. The shell compares each stored sig against
        the live comment's activity sig to derive unread / NEW-reply state.
        """
        author = self._author(parsed)
        with _READ_LOCK:
            data = _load_read_state(self.artifact_dir)
        self._respond_marks(data, author)

    def _respond_marks(self, data: dict, author: str) -> None:
        self._respond(200, json.dumps({"author": author, "read": self._reviewer_state(data, author)}, ensure_ascii=False).encode(), "application/json")

    def _marks_etag(self, data: dict, author: str) -> str:
        """The ETag GET /api/read-state gives these marks."""
        self._capture = []
        try:
            self._respond_marks(data, author)
            return self._capture[0]
        finally:
            self._capture = None

    def _v2_post_read_state(self, parsed):
        """Record that `author` has read the given comments at the given
        activity sigs. Body: {"items": [{"id": "<comment_id>", "sig": "<s>"}]}.
        Idempotent merge; no bus event (viewer bookkeeping, not comment data).
        """
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {}
        items = payload.get("items")
        if not isinstance(items, list):
            self._respond(400, b'{"error":"items list required"}')
            return
        author = self._author(parsed)
        now = _now_iso()
        count = 0
        counts = urllib.parse.parse_qs(parsed.query).get("counts") == ["1"]
        with _READ_LOCK:
            data = _load_read_state(self.artifact_dir)
            before = self._marks_etag(data, author) if counts else None
            record = data.setdefault(_author_key(author), {})
            for it in items:
                if not isinstance(it, dict):
                    continue
                cid = it.get("id")
                if not cid:
                    continue
                record[str(cid)] = {"ts": now, "sig": str(it.get("sig") or "")}
                count += 1
            _save_read_state(self.artifact_dir, data)
            marks = f"{before} {self._marks_etag(data, author)}" if counts else None
        if counts:
            # uzd.10: the counts this mark changes, exactly as GET /api/categories answers them (body and ETag).
            # #40128: and the marks' ETag before and after, so a tab that had them reads only another one's again (38 kB on FLD).
            return self._get_categories({"X-Annotate-Marks": marks})
        self._respond(200, json.dumps({"ok": True, "author": author, "count": count}, ensure_ascii=False).encode(), "application/json")

    def _v2_post_seen(self, parsed):
        """Record that `author` has now seen `version` at the current
        content stamps. Body: {"version": "v4-6"}. Stamps are read live
        from current.meta.json.content_stamps (server-computed at publish
        time) rather than trusted from the client, so a stale/malicious
        client can't fake 'caught up' state.
        """
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(body) if body else {}
        except json.JSONDecodeError:
            payload = {}
        author = self._author(parsed)
        version = payload.get("version")
        if not version:
            self._respond(400, b'{"error":"version required"}')
            return

        meta = self._read_meta()
        stamps = (meta.get("content_stamps") or {}).get(version, {})

        with _SEEN_LOCK:
            data = _load_seen(self.artifact_dir)
            key = _author_key(author)
            data.setdefault(key, {})
            before = data[key].get(version)
            # uzd: re-opening the same version is no news, and every bus append rebuilds History (1-4 s on FLD).
            changed = not (isinstance(before, dict) and before.get("whole_hash") == stamps.get("whole"))
            data[key][version] = {
                "ts": _now_iso(),
                "whole_hash": stamps.get("whole"),
            }
            for versions in data.values():  # older records carry unread section hashes
                for rec in versions.values() if isinstance(versions, dict) else ():
                    if isinstance(rec, dict):
                        rec.pop("section_hashes", None)
            _save_seen(self.artifact_dir, data)

        if changed:
            _bus_append(self.bus_dir, self.slug, {
                "event": "seen_updated",
                "author": author,
                "version": version,
            })
        self._respond(200, json.dumps({"ok": True, "author": author, "version": version}, ensure_ascii=False).encode(), "application/json")

    # ── Static fallthrough ──────────────────────────────────────────
    def _is_public_inert_asset(self, url_path: str) -> bool:
        """Only explicitly published inert assets may cross the origin boundary."""
        try:
            relative = urllib.parse.unquote(url_path, errors="strict").lstrip("/")
            if (not relative.startswith("assets/") or not self._is_public_static(relative)
                    or "\\" in relative or any(ord(char) < 32 for char in relative)):
                return False
            target = _contained_path(self.artifact_dir, relative)
            resolved = target.relative_to(self.artifact_dir.resolve()).as_posix()
            return (resolved.startswith("assets/") and self._is_public_static(resolved)
                    and target.suffix.lower() in _INLINE_PAGE_ASSETS and target.is_file())
        except (UnicodeError, PermissionError, OSError):
            return False

    def _is_public_static(self, relative: str) -> bool:
        parts = relative.split("/")
        if any(not part or part in (".", "..") or part.startswith(".") for part in parts):
            return False
        name = parts[-1].lower()
        if (name in {"comments.json", "current.meta.json", "project.json", "cards.json", "metrics.json",
                     "seen.json", "read-state.json", "weekly-source.md"}
                or name.endswith((".comments.json", ".tmp", ".bak", ".backup", ".lock", ".log", ".ndjson", ".sqlite", ".db", "~"))):
            return False
        if parts[0] in ("assets", "attachments") and len(parts) > 1:
            return True  # These directories are an explicit publication boundary.
        if len(parts) == 1:
            return (relative == self.artifact_file or relative == "current.html"
                    or Path(name).suffix in {".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico",
                                            ".webp", ".avif", ".woff", ".woff2", ".ttf", ".mp4", ".webm", ".ogg", ".mp3", ".wav"})
        return (parts[0] == "versions" and len(parts) == 2 and not self._has_content_dir()
                and Path(name).suffix == ".html" and bool(_VERSION_ID.fullmatch(Path(name).stem)))

    def _serve_static(self, url_path):
        try:
            rel = urllib.parse.unquote(url_path, errors="strict").lstrip("/") or self._default_file()
        except UnicodeError:
            return self._respond(400, b"Invalid path")
        if "\\" in rel or any(ord(char) < 32 for char in rel):
            return self._respond(404, b"Not found")
        try:
            target = _contained_path(self.artifact_dir, rel)
        except PermissionError:
            self._respond(403, b"Forbidden")
            return
        if target == self._meta_path().resolve():
            return self._v2_get_meta()  # Aliases share the publication lock and filtered API.
        from .review_versions import draft_path, shown
        if target.parent.name in ("versions", "content") and _VERSION_ID.fullmatch(target.stem):
            if draft_path(self.artifact_dir, target.stem).exists() and not shown(self._read_meta(), target.stem):
                return self._respond(404, b"Not found")
        if not self._is_public_static(rel):
            return self._respond(404, b"Not found")
        if not self._is_public_static(target.relative_to(self.artifact_dir.resolve()).as_posix()):
            return self._respond(404, b"Not found")
        # Public-exposure gate: for v2-mode slugs that have been migrated to
        # the universal-shell layout (content/ dir present), the old
        # versions/ tree — including archive-baked/ — holds chrome-
        # contaminated baked HTML that nothing in the new shell UI links to.
        # Deny it outright rather than let the generic static fallthrough
        # serve it to anyone hitting the URL directly. Checked against the
        # *resolved* target (post ../ normalization) so this can't be routed
        # around by traversal tricks. Legacy slugs without content/ (e.g.
        # prem-fin) are untouched — _v2_serve_root still reads versions/
        # directly for them via ?v=, and there's no /content alternative yet.
        if self._has_content_dir():
            versions_dir = (self.artifact_dir / "versions").resolve()
            try:
                target.relative_to(versions_dir)
                self._respond(404, b"Not found")
                return
            except ValueError:
                pass
        if not target.exists() or not target.is_file():
            self._respond(404, b"Not found")
            return
        mime = _mime(target.suffix)
        try:
            data = target.read_bytes()
        except OSError:
            self._respond(500, b"Read error")
            return
        # Page-owned HTML may run scripts, but only in an opaque sandbox:
        # never grant the review origin's cookies, API access or top navigation.
        # Proof uploads (including aliases) retain the stricter download policy.
        extra = None
        resolved_rel = target.relative_to(self.artifact_dir.resolve()).as_posix()
        if {rel.split("/", 1)[0], resolved_rel.split("/", 1)[0]} & {"assets", "attachments"}:
            extra = {"Content-Security-Policy": "sandbox"}
            public_asset = self._is_public_inert_asset(url_path)
            if public_asset:
                # Never reuse private media across sessions or expose it via CORS.
                extra["Vary"] = "Cookie, Sec-Fetch-Mode"
            if (rel.split("/", 1)[0] == resolved_rel.split("/", 1)[0] == "assets"
                    and target.suffix.lower() in {".html", ".htm"}):
                extra["Content-Security-Policy"] = "sandbox allow-scripts"
            elif (target.suffix.lower() not in _INLINE_UPLOADS
                  and not (public_asset and target.suffix.lower() in _INLINE_PAGE_ASSETS)):
                filename = re.sub(r'[^A-Za-z0-9_.-]', "_", target.name)[:180] or "download"
                extra["Content-Disposition"] = f'attachment; filename="{filename}"'
        # pagegen stages images as <sha256[:12]>-<name>; verify the prefix
        # against the bytes before granting immutable caching to an upload.
        digest = hashlib.sha256(data).hexdigest()
        hashed_name = re.search(r"(?:^|[-_.])([0-9a-f]{12,64})(?=[-_.]|$)", target.name, re.IGNORECASE)
        immutable = extra and hashed_name and digest.startswith(hashed_name[1].lower())
        self._respond(200, data, content_type=mime,
                      cache_control=_IMMUTABLE if immutable else "no-cache", extra_headers=extra)

    def _default_file(self):
        return self.artifact_file

    # ── Helpers ───────────────────────────────────────────────────────
    def _respond(self, code: int, body: bytes, content_type: str = "application/json",
                 cache_control: str = "no-cache", conditional: bool = False, extra_headers: dict | None = None,
                 representation: tuple[bytes, bool] | None = None):
        route = self._strip_base(urllib.parse.urlsplit(self.path).path)
        # Agent writes can race a reviewer draft too: their returned card is
        # subject to the same privacy boundary as an agent GET.
        if (self.command in ("POST", "PUT") and 200 <= code < 300
                and route.startswith("/api/comments") and self._agent_reader()):
            payload = json.loads(body)
            if isinstance(payload, dict) and "anchor_id" in payload and "id" in payload:
                body = json.dumps(comment_view(payload), ensure_ascii=False).encode()
        poll = self.command in ("GET", "HEAD") and code == 200 and (
            route in {"/comments.json", "/api/read-state", "/api/session-monitor", "/api/categories",
                      "/api/board", "/current.meta.json", "/api/delivery", "/api/history", "/api/project", "/api/poll"}
            or route.startswith("/api/plans/"))
        if poll:
            cache_control, conditional = "private, no-cache", True
            extra_headers = {**(extra_headers or {}), "Vary": ", ".join(filter(None, [
                (extra_headers or {}).get("Vary"), "Cookie", *self._PROXY_MARKERS, "X-Annotate-Agent"]))}
        compressible = content_type.split(";", 1)[0] in _COMPRESSIBLE
        compressed = False
        if representation is not None:
            body, compressed = representation
        elif compressible and body and _accepts_gzip(self.headers.get("Accept-Encoding", "")):
            packed = _gzip(body)
            if len(packed) < len(body):
                body, compressed = packed, True
        etag = ('"' + hashlib.sha256(body).hexdigest() + '"'
                if code == 200 and (conditional or "no-store" not in cache_control) else None)
        if self._capture is not None:  # a read /api/poll asks about: its ETag, nothing sent
            self._capture.append(etag)
            return
        validators = [value.strip().removeprefix("W/") for value in self.headers.get("If-None-Match", "").split(",")]
        if self.command in ("GET", "HEAD") and etag and (etag in validators or "*" in validators):
            code = 304
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        if etag:
            self.send_header("ETag", etag)
        vary = ["Accept-Encoding"] if compressible else []
        if extra_headers and "Vary" in extra_headers:
            vary.append(extra_headers["Vary"])
        if vary:
            self.send_header("Vary", ", ".join(vary))
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        # Mutations may reject before consuming their request body. Closing
        # prevents those unread bytes becoming the next keep-alive request.
        if self.command not in ("GET", "HEAD") or self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length", "0") != "0":
            self.close_connection = True
            self.send_header("Connection", "close")
        for name, value in (extra_headers or {}).items():
            if name != "Vary":
                for item in value if isinstance(value, (list, tuple)) else (value,):
                    self.send_header(name, item)
        try:
            self.end_headers()
            if self.command != "HEAD" and code not in (204, 304):
                self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def log_message(self, fmt, *args):
        # Suppress default access log for static files to reduce noise
        pass


# ────────────────────────────────────────────────────────────────────────────
# Handler factory
# ────────────────────────────────────────────────────────────────────────────
def make_handler(
    artifact_dir: Path,
    artifact_file: str = "current.html",
    public_base_path: str = "",
    slug: str = "",
    bus_dir: Path | None = None,
    skill_dir: Path | None = None,
    local_author: str | None = None,
    local_author_name: str | None = None,
    proxy_urls: tuple[str, ...] = (),
    trusted_access_origins: tuple[str, ...] = (),
) -> type:
    class BoundHandler(AnnotateHandler):
        pass
    BoundHandler.artifact_dir = artifact_dir.resolve()
    BoundHandler.artifact_file = artifact_file
    BoundHandler.public_base_path = public_base_path
    BoundHandler.slug = slug
    BoundHandler.bus_dir = bus_dir
    BoundHandler.skill_dir = skill_dir
    BoundHandler.local_author = local_author
    BoundHandler.local_author_name = local_author_name
    BoundHandler.proxy_urls = proxy_urls
    BoundHandler.trusted_access_origins = trusted_access_origins
    # Cache the current revision per view, encoding and reader, with a separate marked variant.
    BoundHandler._store_responses = {}
    BoundHandler._empty_sends = set()
    BoundHandler._store_builds = {}
    BoundHandler._store_snapshot = None
    BoundHandler._store_merged = None
    BoundHandler._cold_declined = {}
    BoundHandler._store_revision = None
    BoundHandler._item_stamps = {}
    BoundHandler._page_marks = {}
    BoundHandler._list_revision = None
    BoundHandler._list_marks = {}
    BoundHandler._cold_hidden = (None, frozenset())
    BoundHandler._count_rows = (None, None, {})
    BoundHandler._plans_listed = (None, None)
    BoundHandler._categories_answers = {}
    BoundHandler._cold_tallies = {}
    BoundHandler._stamp_checked = {}
    BoundHandler._meta_snapshot = None
    BoundHandler._meta_responses = {}
    BoundHandler._meta_response_lock = threading.Lock()
    BoundHandler._history_responses = {}
    BoundHandler._history_response_lock = threading.Lock()
    BoundHandler._history_bus_cache = {}
    BoundHandler._history_now = {}
    return BoundHandler


_WARM_ROUTES = ("/comments.json?view=page", "/api/categories", "/api/history?latest=1")
_WARM_TOKEN = secrets.token_urlsafe(32)


def _warm_after_change(port: int, base: str, watched: list[Path], interval: float = 1.0, stop=None,
                       readers=lambda: (), page: Path | None = None) -> None:
    """uzd: rebuild what an open reads once the page has changed, so the reviewer's next open finds it built.

    Agents add cards every few minutes (FLD ~16 an hour), and each change made
    the next open rebuild the page store, categories and the last Send
    (FLD ~0.5 s at load 8, 2.7 s at load 25). A same-origin read is a browser
    read, so it fills the exact cache entries a reviewer's open asks for. Categories
    differ per reader (the reviewer reads as their tailnet or Funnel login, not as
    this loopback read), so they are rebuilt for each recent reader too."""
    import urllib.request

    from .store import publish_running
    # Not at start: a page read then would re-register the marks open tabs took before a restart,
    # and they must expire so those tabs adopt the full store. _warm_start does what a start may.
    warmed = last = tuple(_file_key(path) for path in watched)
    waited = 0
    while not (stop and stop.is_set()):
        stamp = tuple(_file_key(path) for path in watched)
        # Once the writer is done (unchanged for a whole interval, or after 5 intervals of steady writes) and
        # no publish is running: mid-command, a rebuild holds the store lock the agent's next step needs
        # (FLD publish waited 2-3 s behind one).
        waited = waited + 1 if stamp != warmed else 0
        settled, last = stamp == last, stamp
        if stamp != warmed and (settled or waited > 5) and not (page and publish_running(page)):
            previous, warmed, waited = warmed, stamp, 0
            reads = [(route, {}) for route in _WARM_ROUTES] + [
                ("/api/categories", {"X-Annotate-Warm-Author": who}) for who in readers()]
            for route, extra in reads:
                request = urllib.request.Request(f"http://127.0.0.1:{port}{base}{route}", headers={
                    "Accept-Encoding": "gzip", "Sec-Fetch-Site": "same-origin", "X-Annotate-Warm": _WARM_TOKEN,
                    **extra})
                try:
                    with urllib.request.urlopen(request, timeout=120) as response:
                        response.read()
                except (OSError, ValueError) as exc:  # The reviewer's own read reports any other error.
                    if getattr(exc, "code", None) == 423:  # a publish began since the check: warm once it ends
                        warmed = previous
                        break
        (stop or threading.Event()).wait(interval)


WARM_START_QUIET = 1.0  # seconds with no request before the start-up parse: restart checks and opens go first


def _warm_start(slug_dir: Path, quiet: float = WARM_START_QUIET) -> None:
    """2p1s: after a restart or release, parse the page's cold generation in memory (cold.preload) once
    the server has had no request for `quiet` s, so the first open skips the parse. It takes no store lock
    and writes nothing; a request that comes first parses as it always did, and the preload then finds it done.
    An open that comes during it waits for its parse (at most cold.PARSE_WAIT, then parses alone) and reuses it;
    any request stops its stamping."""
    from .cold import preload
    while (wait := (mark := AnnotateHandler._last_request) + quiet - time.perf_counter()) > 0:
        time.sleep(wait)
    try:
        preload(slug_dir, lambda: AnnotateHandler._last_request == mark)
    except Exception as exc:  # noqa: BLE001  best effort: the reader validates the generation itself
        with suppress(Exception):  # the log too: nothing leaves this thread
            print(f"  cold: start-up parse skipped: {type(exc).__name__}: {exc}", flush=True)


def _load_signin() -> None:
    """A thread, so a slow or offline Infisical never delays the listener; share links work meanwhile."""
    from . import signin
    while True:
        try:
            signin.load_from_infisical()
            return
        except urllib.error.HTTPError as exc:
            if 400 <= exc.code < 500 and exc.code != 429:
                print(f"  sign-in stays off: Infisical refused ({exc.code})", file=sys.stderr)
                return
            print(f"  sign-in waiting for Infisical ({exc.code})", file=sys.stderr)
        except (OSError, subprocess.SubprocessError) as exc:  # offline at boot, or keychain locked or slow
            print(f"  sign-in waiting for Infisical or the keychain: {type(exc).__name__}", file=sys.stderr)
        except (ValueError, KeyError, TypeError) as exc:
            print(f"  sign-in stays off: [signin] setup failed ({type(exc).__name__})", file=sys.stderr)
            return
        threading.Event().wait(60)


def main():
    parser = argparse.ArgumentParser(
        description="annotate sync server — serve HTML artifact and persist comments to disk"
    )
    parser.add_argument(
        "--slug-dir",
        type=str,
        required=True,
        help="Path to <slug>/ directory containing current.html, comments.json, versions/, etc.",
    )
    parser.add_argument(
        "--slug",
        type=str,
        default="",
        help="Slug name (used for NDJSON bus filename). Defaults to dirname.",
    )
    parser.add_argument(
        "--bus-dir",
        type=str,
        default="",
        help="Directory for the NDJSON event bus (default: <bus root>/default/)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port to listen on (default: 8765, auto-increments if busy)",
    )
    parser.add_argument(
        "--public-base-path",
        type=str,
        default="",
        help='Public URL prefix to strip from incoming requests (e.g. "/schema-v4-2"). '
             "Default: empty (no stripping).",
    )
    parser.add_argument("--strict-port", action="store_true", help="exit if the requested port is unavailable")
    parser.add_argument(
        "--local-author",
        default="",
        help="Identity fallback for direct localhost/loopback URLs only.",
    )
    parser.add_argument(
        "--local-author-name",
        default="",
        help="Optional display name paired with --local-author.",
    )
    args = parser.parse_args()

    # Normalize public_base_path: ensure leading slash, no trailing slash
    public_base_path = (args.public_base_path or "").strip()
    if public_base_path:
        if not public_base_path.startswith("/"):
            public_base_path = "/" + public_base_path
        public_base_path = public_base_path.rstrip("/")

    local_author = (args.local_author or "").strip() or None
    local_author_name = (args.local_author_name or "").strip() or None
    for label, value in (("--local-author", local_author), ("--local-author-name", local_author_name)):
        if value and ("\r" in value or "\n" in value):
            parser.error(f"{label} must be a single-line value")
    if local_author_name and not local_author:
        parser.error("--local-author-name requires --local-author")

    slug_dir = Path(args.slug_dir).resolve()
    if not slug_dir.exists() or not slug_dir.is_dir():
        print(f"Error: --slug-dir not found or not a directory: {slug_dir}", file=sys.stderr)
        sys.exit(1)
    slug = args.slug or slug_dir.name
    bus_dir = Path(args.bus_dir).resolve() if args.bus_dir else BUS_ROOT / "default"
    skill_dir = WEB_DIR
    reserved = _reserved_ports(slug_dir)
    if args.port in reserved:
        parser.error(f"port {args.port} is registered to {reserved[args.port]}; --slug-dir must be that page's directory")
    port = find_free_port(args.port, slug_dir)
    if args.strict_port and port != args.port:
        parser.error(f"requested port {args.port} is unavailable; no alternate port selected")
    handler = make_handler(
        artifact_dir=slug_dir,
        artifact_file="current.html",
        public_base_path=public_base_path,
        slug=slug,
        bus_dir=bus_dir,
        skill_dir=skill_dir,
        local_author=local_author,
        local_author_name=local_author_name,
    )
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    server = ReviewHTTPServer(("localhost", port), handler)
    if public_base_path:
        url = f"http://localhost:{port}{public_base_path}/"
    else:
        url = f"http://localhost:{port}/"
    print()
    print("  annotate sync server (V2)")
    print("  ─────────────────────────────────────────────")
    print(f"  Open in browser:   {url}")
    print(f"  Slug dir:          {slug_dir}")
    print(f"  Slug:              {slug}")
    print(f"  Comments file:     {slug_dir / 'comments.json'}")
    print(f"  Meta file:         {slug_dir / 'current.meta.json'}")
    print(f"  NDJSON bus:        {bus_dir / (slug + '.ndjson')}")
    if public_base_path:
        print(f"  Public base path:  {public_base_path}")
    if local_author:
        print(f"  Local identity:    {local_author} (direct loopback Host only)")
    print("  ─────────────────────────────────────────────")
    print()
    print("  Ctrl-C to stop. POST/PUT log appears below:")
    print()
    # Warn loudly, never refuse: a page stays up on a mismatched runtime.
    # A thread, so the check never delays the listener `publish` waits for.
    from .version_guard import warn_at_start
    global VERSION_GUARD_PAGE
    VERSION_GUARD_PAGE = (_monitor_project(bus_dir), slug)
    threading.Thread(target=warn_at_start, args=VERSION_GUARD_PAGE, daemon=True).start()
    threading.Thread(target=_load_signin, daemon=True).start()

    try:
        def delivery_loop():
            from .delivery import dispatch_record
            while True:
                try:
                    state_path = STATE_DIR / f"{_monitor_project(bus_dir)}.json"
                    state = json.loads(state_path.read_text())
                    record = state.get("slugs", {}).get(args.slug or Path(args.slug_dir).name)
                    if record:
                        dispatch_record(record, _monitor_project(bus_dir), args.slug or Path(args.slug_dir).name)
                except (OSError, ValueError, TimeoutError):
                    pass
                threading.Event().wait(30)
        threading.Thread(target=delivery_loop, daemon=True).start()
        watched = [slug_dir / "comments.json", slug_dir / "current.meta.json", bus_dir / f"{slug}.ndjson"]
        readers = lambda: [who for who in handler._categories_answers if not who.startswith("agent:")]  # noqa: E731
        threading.Thread(target=_warm_after_change, args=(port, public_base_path, watched),
                         kwargs={"readers": readers, "page": slug_dir}, daemon=True).start()
        threading.Thread(target=_warm_start, args=(slug_dir,), daemon=True).start()
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Server stopped.")


if __name__ == "__main__":
    main()
