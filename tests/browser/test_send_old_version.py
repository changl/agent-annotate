"""agent-annotate-d41, Chang #286: a Send made on an older version while a newer
one is up goes out under the older version, once; the newer version then shows
it as sent. The overlaps are the ones that broke PR #234 (review-pr234-3)."""

import json
import time

import pytest
from single_page import CHROME, feedback, ready, section
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_after_update import publish_next

from agent_annotate import review_history

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
CARD = '#comment-list [data-comment-id="question-11"]'


def stored(directory):
    return [c for items in json.loads((directory / "comments.json").read_text())["anchors"].values() for c in items]


def rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def bus(tmp_path):
    path = tmp_path / "bus" / "sandbox" / "review.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()]


def delivery_ids(tmp_path):
    return {e["delivery_id"] for e in bus(tmp_path) if e.get("event") == "session_push"}


def delivered(tmp_path, text):
    """Rounds in the agent's inbox that carry `text` (an outbox retry repeats its round id)."""
    return len({e["round_id"] for e in bus(tmp_path)
                if e.get("event") == "round_submitted" and text in json.dumps(e.get("answers"))})


def copies_of(directory, text):
    """Every stored comment, reply and own answer that carries `text` (a copy showing an inherited answer is not one)."""
    found = []
    for c in stored(directory):
        decision = c.get("decision") or {}
        own = decision.get("text") == text and not decision.get("inherited") and decision.get("via") != "reply"
        if c.get("text") == text or own:
            found.append(c["id"])
        found += [c["id"] for r in c.get("replies") or [] if r.get("text") == text]
    return found


def second_tab(page):
    """Another tab of the page: it restores the drafts the first one saved."""
    other = page.context.browser.new_context(storage_state=page.context.storage_state()).new_page()
    other.set_default_timeout(5000)
    other.goto(page.url.split("#")[0], wait_until="networkidle")
    ready(other)
    return other


def send(page):
    page.locator("#send-btn").click()
    page.locator("#round-submit-btn").click()


def sent(page):
    send(page)
    page.locator("#round-confirm-backdrop").wait_for(state="hidden")


def type_gf(page, text):
    feedback(page)
    if not page.locator("#gf-ta").is_visible():
        page.locator("#general-feedback-toggle").click()
    page.locator("#gf-ta").fill(text)


def show_newer(page):
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")


def refresh(page):
    page.locator("#aa-fresh").click()
    page.wait_for_function("() => document.querySelector('#content-frame').dataset.version === 'v2'")


def rail(page):
    return page.evaluate("""() => [...document.querySelectorAll('#comment-list .citem')].map(e =>
        [e.dataset.commentId, e.closest('.sec')?.dataset.section || ''])""")


def answered_and_addressed(directory):
    store = json.loads((directory / "comments.json").read_text())
    store["anchors"]["d:q11"][0].update(status="addressed_by_agent", response_text="Done; tell me if anything is off.")
    (directory / "comments.json").write_text(json.dumps(store))


def open_reply(page):
    section(page, "done")
    page.locator(CARD).locator(".citem-line-q").click()
    return page.locator(CARD).locator('[data-reply-for="question-11"]')


@pytest.mark.parametrize("what", ["answer", "typed-answer", "note"])
def test_a_send_on_the_older_version_goes_out_under_it_and_the_newer_version_knows(tmp_path, monkeypatch, what):
    text = "Feedback written on v1 while v2 was already up."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        if what == "note":
            answered_and_addressed(directory)
            page.reload(wait_until="networkidle")
            ready(page)
        feedback(page)
        card = page.locator(CARD)
        if what == "answer":
            card.locator(".decision-btn").first.click()
            page.wait_for_function("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision?.round_pending")
            type_gf(page, text)
        elif what == "typed-answer":
            card.locator('[data-decision-say-ta="question-11"]').fill(text)
        else:
            open_reply(page).fill(text)
        publish_next(tmp_path, directory, page.url.split("#")[0], True)
        show_newer(page)
        # 1. Not refused, not moved: it goes out under v1, the version on screen.
        sent(page)
        wait_sends(sends, 1)
        assert page.evaluate("() => document.querySelector('#content-frame').dataset.version") == "v1"
        assert [r["version"] for r in rounds(directory)] == ["v1"]
        assert text in json.dumps(rounds(directory)[0]["answers"]) and delivered(tmp_path,text) == 1
        # 2. v2 knows: nothing to send, nothing asked again, nothing doubled.
        for reload in (False, True):
            if reload:
                page.reload(wait_until="networkidle")
                ready(page)
            else:
                refresh(page)
            feedback(page)
            expect(page.locator("#send-btn")).to_be_disabled()
            expect(page.locator("#send-count")).to_have_text("0")
            assert not [cid for cid, sec in rail(page) if sec in ("needs", "ready")], rail(page)
        assert len(copies_of(directory, text)) == 1
        v2 = next(c for c in stored(directory) if c["version"] == "v2" and c.get("number") == 11)
        assert (v2.get("decision") or {}).get("verdict") and not v2["decision"].get("round_pending")
        assert len(rounds(directory)) == 1 and len(delivery_ids(tmp_path)) == 1 and len(sends) == 1


def test_the_same_words_sent_again_after_a_new_version_go_out_again(tmp_path, monkeypatch):
    text = "Please double-check the totals."
    note = "Round note: check the totals."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        submit_note = """([v, note]) => fetch('./api/rounds/submit', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify({version: v, note})}).then(r => r.json())"""
        first = page.evaluate(submit_note, ["v1", note])
        wait_sends(sends, 1)
        type_gf(page, text)
        sent(page)
        wait_sends(sends, 2)
        publish_next(tmp_path, directory, page.url.split("#")[0], True)
        show_newer(page)
        refresh(page)
        second = page.evaluate(submit_note, ["v2", note])
        wait_sends(sends, 3)
        type_gf(page, text)
        sent(page)
        wait_sends(sends, 4)
        assert first["delivery_id"] != second["delivery_id"]
        assert [r["version"] for r in rounds(directory)] == ["v1", "v1", "v2", "v2"]
        assert len(copies_of(directory, text)) == 2 and delivered(tmp_path,text) == 2


def test_an_edit_in_a_second_tab_is_sent_as_well(tmp_path, monkeypatch):
    first, edited = "Check the totals.", "The totals are wrong by $500."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        type_gf(a, first)
        publish_next(tmp_path, directory, a.url.split("#")[0], True)
        b = second_tab(a)
        type_gf(b, edited)  # restored from the shared draft, then changed
        held = []
        b.route("**/api/comments?*", lambda route: held.append(route) if route.request.method == "POST" else route.continue_())
        send(b)
        deadline = time.monotonic() + 5
        while not held and time.monotonic() < deadline:
            b.wait_for_timeout(50)
        assert held
        show_newer(a)
        sent(a)  # still on v1
        wait_sends(sends, 1)
        held[0].continue_()
        b.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 2)
        assert len(copies_of(directory, first)) == 1 and len(copies_of(directory, edited)) == 1
        assert delivered(tmp_path,first) == 1 and delivered(tmp_path,edited) == 1
        assert sorted(r["version"] for r in rounds(directory)) == ["v1", "v2"]


def test_one_reply_draft_sent_by_two_tabs_across_a_reissue_goes_out_once(tmp_path, monkeypatch):
    text = "One follow-up, typed once."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        answered_and_addressed(directory)
        a.reload(wait_until="networkidle")
        ready(a)
        feedback(a)
        open_reply(a).fill(text)
        b = second_tab(a)
        held = []
        a.route("**/api/comments/question-11/reply*", lambda route: held.append(route))
        send(a)
        deadline = time.monotonic() + 5
        while not held and time.monotonic() < deadline:
            a.wait_for_timeout(50)
        assert held
        publish_next(tmp_path, directory, a.url.split("#")[0], True)  # #11 asked again under a new id
        show_newer(b)
        refresh(b)
        sent(b)
        wait_sends(sends, 1)
        held[0].continue_()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")
        a.wait_for_timeout(500)
        assert len(copies_of(directory, text)) == 1, copies_of(directory, text)
        assert delivered(tmp_path,text) == 1
        assert [json.dumps(r["answers"]).count(text) for r in rounds(directory)] == [1]


@pytest.fixture
def crash_before_history(monkeypatch):
    """The server dies after the outbox write and before History until the test restarts it
    (Chrome re-sends a POST once when its connection drops)."""
    real, state = review_history.save_round, {"down": True, "crashes": 0}

    def save_round(*args, **kwargs):
        if state["down"]:
            state["crashes"] += 1
            raise SystemExit("killed between the outbox and History")
        return real(*args, **kwargs)
    monkeypatch.setattr(review_history, "save_round", save_round)
    return state


def test_a_retry_after_a_crash_from_the_newer_version_is_the_same_send(tmp_path, monkeypatch, crash_before_history):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        feedback(page)
        page.locator(CARD).locator(".decision-btn").first.click()
        page.wait_for_function("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision?.round_pending")
        send(page)
        expect(page.locator("#round-confirm-sub")).to_contain_text("try again")
        assert crash_before_history["crashes"] and not rounds(directory) and len(delivery_ids(tmp_path)) == 1
        crash_before_history["down"] = False  # restarted
        page.locator("#round-cancel-btn").click()
        publish_next(tmp_path, directory, page.url.split("#")[0], True)
        show_newer(page)
        refresh(page)
        page.route("**/api/history*", lambda route: route.abort())
        sent(page)
        wait_sends(sends, 1)
        assert len(delivery_ids(tmp_path)) == 1
        assert [r["version"] for r in rounds(directory)] == ["v1"]
        # The receipt History shows before its own record arrives names v1 as well.
        assert page.evaluate("() => window.AA.send.receipts()[0].version") == "v1"
        time.sleep(0.3)
        assert len(sends) == 1


def test_a_retry_after_a_crash_on_another_release_is_the_same_send(tmp_path, monkeypatch, crash_before_history):
    """The round id is the same formula on both sides of an upgrade or rollback: pinned to main's value."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        store = json.loads((directory / "comments.json").read_text())
        store["anchors"]["d:q11"][0]["decision"] = {
            "verdict": "select", "option_id": "now", "text": "Ship now", "by": "reviewer@example.com",
            "ts": "2026-12-07T10:00:00Z", "id": "pinned-decision", "round_pending": True}
        (directory / "comments.json").write_text(json.dumps(store))
        page.reload(wait_until="networkidle")
        ready(page)
        send(page)
        expect(page.locator("#round-confirm-sub")).to_contain_text("try again")
        assert delivery_ids(tmp_path) == {PINNED} and not rounds(directory)
        crash_before_history["down"] = False  # restarted on the other release
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        assert delivery_ids(tmp_path) == {PINNED} and [r["id"] for r in rounds(directory)] == [PINNED]


PINNED = "fd57c18594801c209c7416f7"  # main 36430e9 (2.41.3) computes this id for the round above
