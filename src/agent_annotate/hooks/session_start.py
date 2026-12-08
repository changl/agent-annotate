#!/usr/bin/env python3
"""SessionStart notice and safe owner refresh shared by Claude Code and Codex."""

from __future__ import annotations

import json
import select
import sys
from pathlib import Path

# The shell hook can run the packaged file without relying on `annotate` on PATH.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agent_annotate import paths
from agent_annotate.page_names import page_name
from agent_annotate.urls import page_url
from agent_annotate.workspace import candidates, selected_page

_UNREAD = ("pending", "attempting", "accepted", "started", "uncertain")


def unread_round(project: str, slug: str) -> bool:
    """The page's latest Send has not reached its owner's context (no notice or inbox read acknowledged it)."""
    from agent_annotate.delivery import _journal_rows
    rows = _journal_rows(project, slug)
    return bool(rows) and rows[-1].get("state") in _UNREAD


def notice(cwd: Path, session_id: str | None = None, real_start: bool = True) -> str | None:
    """The page line on a real start; after a compaction or resume only when a round sits unread."""
    from agent_annotate.workspace import dispatched_worker
    if dispatched_worker():
        return None  # helpers report through their brief, never the page
    entries = []
    for state_file in paths.STATE_DIR.glob("*.json"):
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
            entries.extend((state.get("project") or state_file.stem, slug, record)
                           for slug, record in state["slugs"].items() if isinstance(record, dict))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    if session_id:
        from agent_annotate.delivery import refresh_session_owners
        refresh_session_owners(session_id, {(p, s): r for p, s, r in entries}, via="start")
    selected = selected_page(candidates(cwd, entries=entries))
    if not selected:
        return None
    project, slug, record = selected
    unread = unread_round(project, slug)
    url = page_url(record)
    if not url or not (real_start or unread):
        return None
    waiting = waiting_count(Path(record["slug_dir"]))
    return (f"annotate: this project's page {page_name(record)} {url} · {waiting} waiting on you"
            + (f" · a round is unread: annotate inbox {project}/{slug} --unread" if unread else ""))


def _may_wait(c) -> bool:
    """False when comment_view's copy cannot need the reviewer. Without a snapshot, a pending
    or discarded decision or a pending reopen, the view keeps status and decision and drops
    only answer_later and unsent reviewer replies (it keeps every agent reply)."""
    from agent_annotate.categories import comment_needs_reviewer
    from agent_annotate.submitted import human
    if not isinstance(c, dict):
        return False
    decision = c.get("decision") if isinstance(c.get("decision"), dict) else {}
    if ("agent_snapshot" in c or c.get("round_pending") or decision.get("round_pending")
            or decision.get("discarded")):
        return True
    replies = c.get("replies") if isinstance(c.get("replies"), list) else []
    return comment_needs_reviewer({**c, "answer_later": None, "replies": [
        r for r in replies if isinstance(r, dict) and not human(r.get("author"))]})


def waiting_count(directory: Path) -> int:
    """Read without the server's normalizing/writing store loader."""
    from agent_annotate.categories import comment_category, comment_needs_reviewer
    from agent_annotate.copy_state import load_copy
    from agent_annotate.hooks.check_comment_bus import _only
    try:
        from agent_annotate.cold import merged
        store = merged(directory, json.loads((directory / "comments.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        store = {}
    from agent_annotate.submitted import copy_view, store_view
    if isinstance(store, dict):
        # store_view deep-copies every item; FLD's 10,000 settled ones took 2 s at load 175.
        # Only a snapshot can move an archived item into the counted anchors.
        keep = {"anchors": _may_wait, "archived": lambda c: isinstance(c, dict) and "agent_snapshot" in c}
        store = {**store, **{area: _only(store[area], keep[area], lambda c: c) for area in keep if area in store}}
    store = store_view(store)
    count = 0
    for comments in (store.get("anchors") or {}).values():
        for comment in comments:
            if not isinstance(comment, dict):
                continue
            if comment_category(comment) == "library" and (comment.get("target") or {}).get("copy_revision"):
                continue
            count += comment_needs_reviewer(comment)
    try:
        count += sum(block.get("status") == "needs_you" and
                     not any(revision.get("round_pending") for revision in block["revisions"])
                     for block in copy_view(load_copy(directory))["blocks"])
    except (OSError, ValueError):
        pass
    return count


def main() -> int:
    """A visible line and the same context for the agent; never block a session."""
    try:
        payload = {}
        # Twenty sessions resuming at once after a reboot can be slower than 10 ms to write.
        if not sys.stdin.isatty() and select.select([sys.stdin], [], [], 1)[0]:
            payload = json.load(sys.stdin)
        payload = payload if isinstance(payload, dict) else {}
        cwd = payload.get("cwd")
        from agent_annotate.hooks.check_comment_bus import _session_id
        # A compaction or resume keeps the page in context: one notice per real start.
        line = notice(Path(cwd) if cwd else Path.cwd(), session_id=_session_id(payload),
                      real_start=payload.get("source") not in ("compact", "resume"))
        if line:
            print(json.dumps({"systemMessage": line, "hookSpecificOutput": {
                "hookEventName": "SessionStart", "additionalContext": line}}, ensure_ascii=False))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
