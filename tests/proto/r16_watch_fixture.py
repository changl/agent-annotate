"""r16 track fixture, on main's Milestones since P4: the r16 Needs you page with a board and his three Keeping an eye on
examples tracked as milestones (milestones.track, as `annotate milestone` writes them), with the facts from
round16/attach-track. Dates count back from now; the store row has no change in 4 weeks and was opened before.
The caller points ANNOTATE_BD at the fake bd make() writes beside the page (an empty board: no progress to read)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from r16_fixture import make as make_page

BOARD = {"url": "https://board.example.test/p/fld", "project": "fld", "label": "Beads", "prefix": "FLD"}


def make(root: Path) -> Path:
    from milestone_beads import install

    from agent_annotate import milestones as m
    from agent_annotate.project_state import save_project
    page = make_page(root)
    install(page.parent, rows=[])
    save_project(page, {"modules": [], "board": dict(BOARD, dir=str(page.parent))})
    now = datetime.now(timezone.utc)
    ago = lambda days: now - timedelta(days=days)  # noqa: E731
    for days, text in ((14, "Google rejected build 103 for open testing: no results when signed out, no test-drive mode."),
                       (13, "You: “Keep Android Auto”. Fix all three first, then upload build 104."),
                       (0, "Open testing still serves build 93. Build 104 goes to Google after your answer on #39340.")):
        m.track(page, "FLD-26f6j", title="Android open testing", status="Waiting on you", update=text, now=ago(days))
    m.track(page, "FLD-26f6j", next_step="your answer on #39340",
            done_when="Google approves build 104 and anyone with the link can install it.", now=ago(0))
    m.track(page, "FLD-hwkj", title="Store release requirements, iPhone and Android", status="Blocked", now=ago(31),
            update="Android: 4 of 43 ready. iPhone: 8 of 38 ready.",
            next_step="the Play Console forms, then the iPhone legal checks")
    m.track(page, "FLD-7jl3z", title="Why UAT runs on merges that change nothing it checks", status="No one on it", now=ago(0),
            update="Found: the UAT watcher marks a server merge as tested even when no product test ran.",
            next_step="a worker fixes the watcher once the #159 change merges")
    m.review(page, [{"op": "seen", "bead": "FLD-hwkj"}])  # opened before: not New
    return page
