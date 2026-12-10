"""Fix-UI S1: Send reports the truth, sends what it lists, and answers keep their comments."""

import json
import time

import pytest
from single_page import browser_page, feedback, go, ready, section
from test_card_layout import CHROME
from test_single_page_acceptance import workspace  # noqa: F401
from test_workspace_intent import _page

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

REVIEWER = "reviewer@example.com"


def _store(directory):
    return json.loads((directory / "comments.json").read_text())


def _comment(directory, cid):
    for items in _store(directory)["anchors"].values():
        for c in items:
            if c["id"] == cid:
                return c
    raise AssertionError(f"{cid} not in the store")


def _saved_decision(directory, cid, expected, timeout=10.0):
    # The card redraws before its save reaches disk; under a full suite's load the write lands later.
    deadline = time.monotonic() + timeout
    while (text := (_comment(directory, cid).get("decision") or {}).get("text")) != expected and time.monotonic() < deadline:
        time.sleep(0.1)
    return text


def _add(directory, *items):
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    for item in items:
        store["anchors"].setdefault(item["anchor_id"], []).append(item)
    path.write_text(json.dumps(store))


def _rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _events(tmp_path, name):
    path = tmp_path / "bus" / "items-model.ndjson"
    events = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    return [e for e in events if e.get("event") == name]


def _pushes(tmp_path):
    return _events(tmp_path, "session_push")


def _send_failures(tmp_path):
    return _events(tmp_path, "send_failed")


def _slow_store(page, ms, after_submit=False):
    # The page's store reads answer ms later (after a Send's submit only, with after_submit). Delayed in the
    # page, so a read's own timeout, set when it starts, still cuts it off; no Playwright handler waits.
    page.evaluate("""([ms, after]) => {
      const real = window.fetch;
      let on = !after;
      window.fetch = (url, opts) => {
        const u = String(url);
        if (u.includes('/api/rounds/submit')) on = true;
        if (!on || !u.includes('comments.json')) return real(url, opts);
        window.__slowReads = (window.__slowReads || 0) + 1;
        return new Promise(r => setTimeout(r, ms)).then(() => real(url, opts));
      };
    }""", [ms, after_submit])


NOT_SENT ="Not sent: the connection dropped or timed out. Your answers are saved on this page. Press Send again."


def _review_note(directory):
    # A reviewer's own open comment, never pushed: it goes with Send's push.
    _add(
        directory,
        {
            "id": "note-1",
            "anchor_id": "s:checks",
            "text": "Check the build date.",
            "author": REVIEWER,
            "created_at": "2026-10-03T10:00:00Z",
            "version": "v1",
            "status": "open",
        },
    )


def _answer_and_open_send(page):
    feedback(page)
    page.locator('.citem[data-comment-id="question-11"] .decision-btn').first.click()
    section(page, "ready")
    playwright.expect(page.locator("#send-count")).to_have_text("2")
    page.locator("#send-btn").click()
    playwright.expect(page.locator("#sum-send-n")).to_have_text("2")


# ── UI-2: one Send, one wake-up; a failed Send keeps its items pending ────
def test_ui2_the_round_carries_the_comment_so_a_send_wakes_the_owner_once(tmp_path, workspace):  # noqa: F811
    # Chang, 2026-10-10: an answer plus a comment used to arrive as two prompts.
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        _answer_and_open_send(page)
        page.route("**/api/push-session*", lambda route: route.abort())  # never needed with a round
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        playwright.expect(page.locator("#send-count")).to_have_text("0")
        assert _comment(workspace, "note-1").get("flagged_for_session") is True
        assert not _comment(workspace, "question-11")["decision"].get("round_pending")
        pushes = _pushes(tmp_path)
        assert len(pushes) == 1 and sorted(pushes[0]["comment_ids"]) == ["note-1", "question-11"]
        rounds = _rounds(workspace)
        assert len(rounds) == 1
        labels = [line["label"] for line in rounds[0]["receipt"]]
        assert "#11 · When should we release?" in labels and any("Check the build date." in label for label in labels)
        playwright.expect(page.locator("#send-note")).to_have_text("Waiting for the agent (2)")
        assert _send_failures(tmp_path) == []


def test_send_goes_through_when_the_store_read_takes_12_seconds(tmp_path, workspace):  # noqa: F811
    # agent-annotate-3ycf: Send re-reads the store first; on Chang's link that took 10-12 s, past the 10 s limit.
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        _answer_and_open_send(page)
        _slow_store(page, 12_000)
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden", timeout=60_000)
        assert page.evaluate("() => window.__slowReads") >= 1
        playwright.expect(page.locator("#send-count")).to_have_text("0", timeout=30_000)
        assert not _comment(workspace, "question-11")["decision"].get("round_pending")
        assert _comment(workspace, "note-1").get("flagged_for_session") is True
        assert len(_rounds(workspace)) == 1 and _send_failures(tmp_path) == []


def test_send_goes_with_the_store_the_page_holds_when_its_read_fails(tmp_path, workspace):  # noqa: F811
    # agent-annotate-3ycf: the server works out what is pending, so a failed read need not stop the Send.
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        _answer_and_open_send(page)
        page.route("**/comments.json*", lambda route: route.abort())
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        assert not _comment(workspace, "question-11")["decision"].get("round_pending")
        assert _comment(workspace, "note-1").get("flagged_for_session") is True
        assert len(_rounds(workspace)) == 1 and _send_failures(tmp_path) == []
        page.unroute("**/comments.json*")
        page.reload()
        ready(page)
        playwright.expect(page.locator("#send-count")).to_have_text("0")


def _pick(page, card, text):
    # An answer in words, saved as the browser does (it waits for Send).
    assert page.evaluate("""async ([id, text]) => (await fetch('./api/comments/' + id + '/decision', {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({verdict: 'comment', text, defer_push: true})})).status""",
                         [card, text]) == 200


def _open_send(page):
    page.evaluate("() => AnnotateDocs.reload()")
    playwright.expect(page.locator("#send-count")).to_have_text("1")
    page.locator("#send-btn").click()


def _tab(page, base):
    other = page.context.browser.new_page(viewport={"width": 1440, "height": 960})  # the same local reviewer
    other.goto(base + "#view=review", wait_until="networkidle")
    ready(other)
    return other


def _publish_v2(directory, tmp_path, base, reworded):
    from types import SimpleNamespace
    from urllib.parse import urlsplit

    from test_version_ready import _ready, _stage_round
    card = {k: _comment(directory, "question-11")[k] for k in ("number", "text", "decision_request")}
    card.update(anchor_id="d:q11", version="v2")
    card["decision_request"] = dict(card["decision_request"], evidence=[{"anchor": "s:evidence", "label": "Build result"}],
                                    **({"prompt": "New release window?"} if reworded else {}))
    _, draft = _stage_round(directory, tmp_path, cards=[card])
    assert _ready(SimpleNamespace(server_port=urlsplit(base).port), draft, [card])[0] == 200
    return next(c["id"] for c in _store(directory)["anchors"]["d:q11"] if c["version"] == "v2")


@pytest.mark.parametrize("reworded", [False, True])
def test_a_send_without_a_fresh_store_sends_only_what_its_summary_showed(tmp_path, workspace, reworded):  # noqa: F811
    # 3ycf review: a stale tab's Send also sent the answer another tab gave on a reworded v2.
    with browser_page(tmp_path, workspace) as (page, base):
        _pick(page, "question-11", "Words written on V1")
        _open_send(page)
        newer = _publish_v2(workspace, tmp_path, base, reworded)
        if reworded:
            _pick(_tab(page, base), newer, "Words written on V2")
        page.route("**/comments.json*", lambda route: route.abort())
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        # Same words: the answer moved to the v2 copy and goes with it, under the version he sent from.
        assert [(r["version"], a["comment_id"] == newer, a["text"]) for r in _rounds(workspace) for a in r["answers"]] == [
            ("v1", not reworded, "Words written on V1")]
        if reworded:
            assert _comment(workspace, newer)["decision"]["round_pending"] is True


def test_a_second_send_of_an_answer_already_sent_says_so(tmp_path, workspace):  # noqa: F811
    # 3ycf review: the second tab's Send got a no-op and still said "Waiting for the agent (1)" with 1 ready.
    with browser_page(tmp_path, workspace) as (page, base):
        other = _tab(page, base)
        _pick(page, "question-11", "One answer")
        _open_send(page)
        _open_send(other)
        page.route("**/comments.json*", lambda route: route.abort())
        other.locator("#round-submit-btn").click()
        other.locator("#round-confirm-backdrop").wait_for(state="hidden")
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        playwright.expect(page.locator("#send-note")).to_have_text("Already sent (1)")
        playwright.expect(page.locator("#send-count")).to_have_text("0")
        assert len(_rounds(workspace)) == 1 and _send_failures(tmp_path) == []


def test_a_send_whose_answer_was_lost_after_it_landed_counts_as_sent(tmp_path, workspace):  # noqa: F811
    # 3ycf review: the round committed, only its response was dropped, and a send_failed claimed 2 waiting.
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        _answer_and_open_send(page)

        def lose_answer(route):
            route.fetch(max_retries=0)
            route.abort()

        page.route("**/api/rounds/submit*", lose_answer)
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        playwright.expect(page.locator("#send-count")).to_have_text("0")
        assert len(_rounds(workspace)) == 1 and _send_failures(tmp_path) == []


def test_a_failed_send_is_reported_before_the_page_reads_back(tmp_path, workspace):  # noqa: F811
    # 3ycf review: the report waited for the read-back, so closing the tab while it hung left no trace.
    with browser_page(tmp_path, workspace) as (page, _):
        _pick(page, "question-11", "Still waiting")
        _open_send(page)
        page.route("**/api/rounds/submit*", lambda route: route.abort())
        _slow_store(page, 60_000, after_submit=True)  # the read-back hangs past the check below
        page.locator("#round-submit-btn").click()
        deadline = time.monotonic() + 5
        while not _send_failures(tmp_path) and time.monotonic() < deadline:
            page.wait_for_timeout(100)
        assert page.evaluate("() => window.__slowReads") >= 1
        assert [(e["stage"], e["pending"]) for e in _send_failures(tmp_path)] == [("round", 1)]
        assert _comment(workspace, "question-11")["decision"]["round_pending"] is True


def test_the_send_receipt_does_not_wait_for_a_slow_read_back(tmp_path, workspace):  # noqa: F811
    # 3ycf review: after the round landed, the summary stayed open for the 12 s read-back.
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        _answer_and_open_send(page)
        _slow_store(page, 12_000, after_submit=True)
        started = time.monotonic()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden", timeout=60_000)
        assert time.monotonic() - started < 6
        playwright.expect(page.locator("#send-count")).to_have_text("0", timeout=30_000)  # when the read-back lands
        assert len(_rounds(workspace)) == 1


def test_ui2_push_failure_keeps_the_comment_pending_and_a_retry_sends_it(tmp_path, workspace):  # noqa: F811
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        playwright.expect(page.locator("#send-count")).to_have_text("1")
        page.locator("#send-btn").click()
        page.route("**/api/push-session*", lambda route: route.abort())
        page.locator("#round-submit-btn").click()
        playwright.expect(page.locator("#round-confirm-sub")).to_have_text(NOT_SENT)
        playwright.expect(page.locator("#send-count")).to_have_text("1")
        assert not _comment(workspace, "note-1").get("flagged_for_session")
        assert _rounds(workspace) == []
        page.unroute("**/api/push-session*")
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        playwright.expect(page.locator("#send-count")).to_have_text("0")
        assert _comment(workspace, "note-1").get("flagged_for_session") is True
        assert "Check the build date." in _rounds(workspace)[0]["receipt"][0]["label"]


def test_ui2_round_failure_keeps_the_verdict_and_the_comment_pending(tmp_path, workspace):  # noqa: F811
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        _answer_and_open_send(page)
        page.route("**/api/rounds/submit*", lambda route: route.abort())
        page.locator("#round-submit-btn").click()
        playwright.expect(page.locator("#round-confirm-sub")).to_have_text(NOT_SENT)
        playwright.expect(page.locator("#send-count")).to_have_text("2")
        assert _comment(workspace, "question-11")["decision"]["round_pending"] is True
        assert not _comment(workspace, "note-1").get("flagged_for_session")
        assert _rounds(workspace) == [] and _pushes(tmp_path) == []
        # agent-annotate-3ycf: the failure leaves a trace the owner sees, not a draft.
        deadline = time.monotonic() + 5
        while not _send_failures(tmp_path) and time.monotonic() < deadline:
            time.sleep(0.1)
        [failed] = _send_failures(tmp_path)
        assert (failed["stage"], failed["status"], failed["pending"]) == ("round", 0, 2) and not failed.get("deferred")


def test_ui2_nothing_sent_says_failed_and_records_nothing(tmp_path, workspace):  # noqa: F811
    _review_note(workspace)
    with browser_page(tmp_path, workspace) as (page, _):
        _answer_and_open_send(page)
        page.route("**/api/rounds/submit*", lambda route: route.abort())
        page.route("**/api/push-session*", lambda route: route.abort())
        page.locator("#round-submit-btn").click()
        playwright.expect(page.locator("#round-confirm-sub")).to_have_text(NOT_SENT)
        playwright.expect(page.locator("#send-count")).to_have_text("2")
        assert page.locator("#round-submit-btn").is_enabled()
        assert _rounds(workspace) == []
        assert page.evaluate("() => AA.send.receipts().length") == 0


# ── UI-5: Send sends exactly what its summary lists ───────────────────────
def test_ui5_finding_answered_outside_a_send_is_listed_counted_and_pushed(tmp_path, workspace):  # noqa: F811
    _add(
        workspace,
        {
            "id": "finding-22",
            "number": 22,
            "category": "findings",
            "anchor_id": "finding:focus",
            "text": "Focus ring is missing.",
            "author": "agent:review-test",
            "created_at": "2026-10-02T10:00:00Z",
            "version": "v1",
            "status": "open",
            "finding": {"set": "design", "title": "Focus ring"},
            "decision_request": {
                "prompt": "Add a focus ring?",
                "options": [{"id": "fix", "label": "Fix it"}, {"id": "keep", "label": "Keep it"}],
                "requested_at": "2026-10-02T10:00:00Z",
            },
            "decision": {"verdict": "select", "text": "Fix it", "by": REVIEWER, "ts": "2026-10-02T11:00:00Z"},
        },
    )
    with browser_page(tmp_path, workspace) as (page, _):
        playwright.expect(page.locator("#send-count")).to_have_text("1")
        page.locator("#send-btn").click()
        tab = page.locator('[data-sum-tab="findings"]')
        assert tab.locator(".sp-sum-cat .badge").inner_text() == "1"
        assert "Focus ring" in tab.inner_text() and "Fix it" in tab.inner_text()
        assert page.locator("#sum-send-n").inner_text() == "1"
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        playwright.expect(page.locator("#send-count")).to_have_text("0")
        pushes = _pushes(tmp_path)
        assert len(pushes) == 1 and pushes[0]["comment_ids"] == ["finding-22"]
        receipt = _rounds(workspace)[-1]["receipt"]
        assert len(receipt) == 1 and receipt[0]["cat"] == "findings"
        assert "Focus ring" in receipt[0]["label"] and receipt[0]["answer"] == "Fix it"



def test_ui5_library_question_answered_outside_a_send_is_listed_and_pushed(tmp_path, workspace):  # noqa: F811
    # The fixture's Library question (#9) was answered but never sent; open, it
    # goes with the Send, so the Library tab lists and counts it.
    store = _store(workspace)
    store["anchors"]["copy:hero"][0]["status"] = "open"
    (workspace / "comments.json").write_text(json.dumps(store))
    with browser_page(tmp_path, workspace) as (page, _):
        # With a Review answer pending too, the push carries both.
        feedback(page)
        page.locator('.citem[data-comment-id="question-11"] .decision-btn').first.click()
        section(page, "ready")
        page.locator("#send-btn").click()
        tab = page.locator('[data-sum-tab="library"]')
        assert tab.is_visible() and tab.locator(".sp-sum-cat .badge").inner_text() == "1"
        assert "Which library wording?" in tab.inner_text()
        assert page.locator("#sum-send-n").inner_text() == "2"
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        playwright.expect(page.locator("#send-count")).to_have_text("0")
        pushes = _pushes(tmp_path)
        # One Send, one wake-up: the round carries the Review verdict and the comment.
        assert [p["comment_ids"] for p in pushes] == [["question-11", "library-9"]]
        receipt = [line for r in _rounds(workspace) for line in r.get("receipt", [])]
        assert sorted(line["cat"] for line in receipt) == ["library", "review"]

# ── UI-14: Discard pending shows the answer the agent has ─────────────────
def test_ui14_discard_shows_the_sent_answer_again(tmp_path):
    directory = _page(tmp_path)
    with browser_page(tmp_path, directory) as (page, _):
        feedback(page)
        card = page.locator('.citem[data-comment-id="question-11"]')
        card.locator(".decision-btn").first.click()
        section(page, "ready")
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        card.locator('[data-action="open-card"]').click()
        card.locator('[data-decision-action="change"]').click()
        card.locator(".decision-btn").nth(1).click()
        section(page, "ready")
        playwright.expect(card.locator(".ans")).to_have_text("Ship later")
        page.locator("#send-btn").click()
        page.locator("#round-discard-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        assert _comment(directory, "question-11")["decision"]["text"] == "Ship now"
        playwright.expect(card.locator(".ans")).to_have_text("Ship now")


# ── UI-15: changing an option keeps the comment sent with it ──────────────
def test_ui15_changing_the_option_keeps_the_earlier_comment(tmp_path):
    directory = _page(tmp_path)
    with browser_page(tmp_path, directory) as (page, _):
        feedback(page)
        card = page.locator('.citem[data-comment-id="question-11"]')
        card.locator(".decision-say-ta").fill("Both builds passed.")
        card.locator(".decision-btn").first.click()
        section(page, "ready")
        assert _saved_decision(directory, "question-11", "Ship now\n\nBoth builds passed.") == "Ship now\n\nBoth builds passed."
        card.locator('[data-action="open-card"]').click()
        card.locator('[data-decision-action="change"]').click()
        card.locator(".decision-btn").nth(1).click()
        section(page, "ready")
        playwright.expect(card.locator(".ans")).to_contain_text("Ship later")
        assert _saved_decision(directory, "question-11", "Ship later\n\nBoth builds passed.") == "Ship later\n\nBoth builds passed."
        # A new note adds on; it never replaces the earlier one (2026-10-30).
        card.locator('[data-action="open-card"]').click()
        card.locator(".decision-say-ta").fill("Wait for the copy review.")
        card.locator('[data-note-action="add"]').click()
        playwright.expect(card.locator(".answer-note-txt")).to_have_text(["Both builds passed.", "Wait for the copy review."])
        assert _comment(directory, "question-11")["decision"]["text"] == "Ship later\n\nBoth builds passed."


# ── UI-26: the Plans tab counts the revision on screen (final/) ───────────
def test_ui26_plans_tab_counts_follow_an_older_revision(tmp_path, workspace):  # noqa: F811
    publish_plan_revision(
        workspace,
        "launch",
        '<!doctype html><html><head><title>Launch plan</title></head><body><div class="aa"><section data-anchor-id="s:launch"><h2>Launch</h2><p>Verify all tabs before launch, twice.</p></section></div></body></html>',
        title="Launch plan",
    )
    for n in (1, 2):
        _add(
            workspace,
            {
                "id": f"plan-note-{n}",
                "category": "plans",
                "doc": "plan:launch",
                "anchor_id": "s:launch",
                "text": f"Plan note {n}.",
                "author": "agent:planner",
                "created_at": "2026-10-02T10:00:00Z",
                "version": "v1",
                "status": "open",
            },
        )
    with browser_page(tmp_path, workspace) as (page, _):
        tab = page.locator('#aa-tabs [data-view="plans"]')
        go(page, "plans", plan="launch")
        latest = tab.get_attribute("aria-label")
        go(page, "plans", plan="launch", v="v1")
        playwright.expect(page.locator("#view-hd-sub-doc")).to_contain_text("v1")
        own = page.evaluate("() => AnnotateDocs.counts('plans')")
        assert own["unread"] == 3 and own["needs"] == 1
        playwright.expect(tab).to_have_attribute("aria-label", "Plans, 1 needs you · 3 unread")
        assert latest != "Plans, 1 needs you · 3 unread"
        go(page, "plans", plan="launch", v="v2")
        playwright.expect(tab).to_have_attribute("aria-label", latest)
