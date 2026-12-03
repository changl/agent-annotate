"""P8a fixture: the r16 flagged sandbox page plus classic's own test data for each gap.

- Plans: tests/browser/test_plans_index.py's plans (tracking, approved, reference, a hidden and an archive one, a managed decision),
  a second revision of dns-records (D5), and a card on dns-records that waits on him (Proposed, D2).
- Long pages: tests/browser/test_long_pages_browser.py's archive page with its size, and this page's size.
- Archived: archived.json beside the page (tests/browser/test_archive_browser.py), when asked.
"""

from __future__ import annotations

import json
from pathlib import Path

from r16_fixture import make as r16_make

from agent_annotate.categories import publish_plan_revision


def make(root: Path, archived: bool = False, slug: str = "fld-fixture") -> Path:
    page = r16_make(root, slug)
    publish_plan_revision(page, "tester-tracking", "<h1>Tester tracking</h1>", title="Tester tracking", section="tracking")
    publish_plan_revision(page, "route-central", "<h1>Route central</h1>", title="Route central plan", section="approved")
    publish_plan_revision(page, "dns-records", "<h1>DNS records</h1><p>Point the apex at the old host.</p>", title="DNS records")
    publish_plan_revision(page, "dns-records", "<h1>DNS records</h1><p>Point the apex at the new host, with a one hour TTL.</p>")
    publish_plan_revision(page, "rally-archive", "<h1>Archive</h1>", title="Rally archive 2026-10")
    meta = page / "plans" / "rally-archive" / "meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "section": "archive"}))
    publish_plan_revision(page, "archive-2026-10-20", "<!DOCTYPE html><html><body><p>old</p></body></html>",
                          title="Archive Oct 2–20 · Gamma", section="archive")
    meta = page / "plans" / "archive-2026-10-20" / "meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()),
                                "archive": {"sections": 3, "screenshots": 4, "from": "2026-10-02", "to": "2026-10-20"}}))
    store = json.loads((page / "comments.json").read_text())
    store["approved_plans"] = {
        "decision-route-row": {"title": "Add a Route planner row?", "current": "v1", "managed": True,
                               "history": [{"version": "v1", "label": "Decided"}]},
        "rally-email": {"title": "Send the rally email?", "current": "v1", "section": "hidden", "managed": True,
                        "history": [{"version": "v1", "label": "Approved"}]}}
    store["anchors"]["plan-dns"] = [{
        "id": "cdns", "number": 39400, "anchor_id": "plan-dns", "category": "plans", "doc": "plan:dns-records", "version": "v2",
        "status": "open", "author": "agent:fixture", "created_at": "2026-11-26T06:00:00Z", "text": "Approve the DNS plan?",
        "decision_request": {"prompt": "Approve the DNS plan?", "options": [{"id": "ok", "label": "Approve"}, {"id": "no", "label": "Not yet"}]}}]
    (page / "comments.json").write_text(json.dumps(store))
    (page / "plan-topics.json").write_text(json.dumps({"topics": [
        {"name": "Rally & navigation", "words": ["route", "rally"]}, {"name": "Release & testing", "words": ["uat"]}]}))
    meta = page / "current.meta.json"
    m = json.loads(meta.read_text())
    m["history"][-1].update(sections=2, screenshots=1)  # this page's size, as publish records it (long_pages.size_of)
    meta.write_text(json.dumps(m))
    if archived:
        (page / "archived.json").write_text(json.dumps({"at": "2026-10-16T00:00:00Z", "why": "Superseded"}))
    return page
