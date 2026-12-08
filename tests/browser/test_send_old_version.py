"""agent-annotate-d41, Chang #286: a Send made on an older version while a newer
one is up goes out under the older version, once; the newer version then shows
it as sent. The overlaps are the ones that broke PR #234 (review-pr234-3)."""

import json
import time

import pytest
from single_page import CHROME, feedback, history, ready, section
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


# ── review-pr252: the first fix round ──────────────────────────────────

def held(page, pattern):
    """Hold the next request to `pattern`; returns a function that waits for it."""
    routes = []
    page.route(pattern, lambda route: routes.append(route))

    def take():
        deadline = time.monotonic() + 5
        while not routes and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert routes, "the request was not made"
        return routes.pop(0)
    return take


def same_profile_tab(page):
    """Another tab in the same browser profile: it shares the drafts as they change."""
    with page.context.expect_page() as info:
        page.evaluate("u => { window.open(u); }", page.url.split("#")[0])
    other = info.value
    other.set_default_timeout(5000)
    other.wait_for_load_state("networkidle")
    ready(other)
    return other


def test_one_typed_answer_sent_by_two_tabs_across_a_reissue_goes_out_once(tmp_path, monkeypatch):
    text = "One typed answer across the reissue."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        feedback(a)
        a.locator(CARD).locator('[data-decision-say-ta="question-11"]').fill(text)
        b = second_tab(a)
        take = held(a, "**/api/comments/question-11/decision*")
        send(a)
        first = take()
        publish_next(tmp_path, directory, a.url.split("#")[0], True)  # #11 asked again under a new id
        show_newer(b)
        refresh(b)
        sent(b)
        wait_sends(sends, 1)
        first.continue_()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")
        expect(a.locator("#send-note")).to_contain_text("Already sent")
        assert len(copies_of(directory, text)) == 1 and delivered(tmp_path, text) == 1
        assert [r["version"] for r in rounds(directory)] == ["v2"]
        time.sleep(0.3)
        assert len(sends) == 1


def test_a_reply_draft_saved_before_drafts_had_ids_goes_out_once(tmp_path, monkeypatch):
    text = "Follow-up restored from before the release change."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        answered_and_addressed(directory)
        a.reload(wait_until="networkidle")
        ready(a)
        open_reply(a).fill(text)
        a.evaluate("""() => {
            const key = Object.keys(localStorage).find(k => k.startsWith('annotate:drafts:') && k.endsWith(':review'));
            const draft = JSON.parse(localStorage.getItem(key));
            delete draft['id:question-11'];  // as 2.41 stored it
            localStorage.setItem(key, JSON.stringify(draft));
        }""")
        a.reload(wait_until="networkidle")
        ready(a)
        b = same_profile_tab(a)
        take = held(a, "**/api/comments/question-11/reply*")
        send(a)
        first = take()
        publish_next(tmp_path, directory, a.url.split("#")[0], True)
        show_newer(b)
        refresh(b)
        sent(b)
        wait_sends(sends, 1)
        first.continue_()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")
        a.wait_for_timeout(300)
        assert len(copies_of(directory, text)) == 1 and delivered(tmp_path, text) == 1
        assert [r["version"] for r in rounds(directory)] == ["v2"] and len(sends) == 1


def test_send_waits_until_refresh_shows_the_newer_version(tmp_path, monkeypatch):
    text = "Feedback typed while the older version was on screen."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        feedback(page)
        page.locator(CARD).locator(".decision-btn").first.click()
        page.wait_for_function("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision?.round_pending")
        type_gf(page, text)
        publish_next(tmp_path, directory, page.url.split("#")[0], True)
        show_newer(page)
        take = held(page, "**/content?v=v2")
        refresh(page)
        response = take()
        page.locator("#send-btn").click()
        expect(page.locator("#round-submit-btn")).to_be_disabled()  # v1's body is still on screen
        response.continue_()
        expect(page.locator("#round-submit-btn")).to_be_enabled()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        assert [r["version"] for r in rounds(directory)] == ["v2"] and text in json.dumps(rounds(directory)[0]["answers"])


def test_an_older_version_send_leaves_another_tabs_newer_feedback_to_that_tab(tmp_path, monkeypatch):
    mine, theirs = "Old-tab general feedback.", "New-tab text that its reviewer has not confirmed."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        type_gf(a, mine)
        publish_next(tmp_path, directory, a.url.split("#")[0], True)
        show_newer(a)
        b = second_tab(a)
        feedback(b)
        card = b.locator('#comment-list .citem[data-comment-id]:has(.decision-btn)').first
        cid = card.get_attribute("data-comment-id")
        assert cid != "question-11"
        card.locator('[data-decision-say-ta]').fill(theirs)
        card.locator('[data-note-action="add"]').click()
        b.wait_for_function("id => window.AnnotateDocs.comments().find(c => c.id === id).decision?.round_pending", arg=cid)
        a.locator("#send-btn").click()
        expect(a.locator("#round-confirm-backdrop")).not_to_contain_text(theirs)
        a.locator("#round-submit-btn").click()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        saved = rounds(directory)
        assert [r["version"] for r in saved] == ["v1"]
        assert mine in json.dumps(saved[0]["answers"]) and theirs not in json.dumps(saved[0]["answers"])
        # Still the new tab's to send, under v2; the old tab's note (restored there too) goes once.
        b.reload(wait_until="networkidle")
        ready(b)
        sent(b)
        wait_sends(sends, 2)
        assert [r["version"] for r in rounds(directory)] == ["v1", "v2"]
        assert delivered(tmp_path, theirs) == 1 and delivered(tmp_path, mine) == 1 and len(copies_of(directory, mine)) == 1


def test_a_send_keeps_another_tabs_edit_of_the_shared_draft(tmp_path, monkeypatch):
    first, edited = "First tab draft.", "Second tab changed its restored draft."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        type_gf(a, first)
        b = same_profile_tab(a)
        type_gf(b, edited)
        expect(a.locator("#gf-ta")).to_have_value(first)
        sent(a)
        wait_sends(sends, 1)
        b.reload(wait_until="networkidle")
        ready(b)
        expect(b.locator("#send-count")).to_have_text("1")
        sent(b)
        wait_sends(sends, 2)
        assert len(copies_of(directory, first)) == 1 and len(copies_of(directory, edited)) == 1
        assert delivered(tmp_path, first) == 1 and delivered(tmp_path, edited) == 1


def test_a_tab_whose_reply_another_tab_sent_shows_no_second_receipt(tmp_path, monkeypatch):
    text = "One shared reply with a draft ID."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        answered_and_addressed(directory)
        a.reload(wait_until="networkidle")
        ready(a)
        open_reply(a).fill(text)
        b = same_profile_tab(a)
        take = held(a, "**/api/comments/question-11/reply*")
        send(a)
        first = take()
        publish_next(tmp_path, directory, a.url.split("#")[0], True)
        show_newer(b)
        refresh(b)
        sent(b)
        wait_sends(sends, 1)
        first.continue_()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")
        expect(a.locator("#send-note")).to_contain_text("Already sent")
        history(a)
        a.wait_for_function("() => window.AnnotateDocs.sentRounds().some(r => r.version === 'v2')")
        assert [r["version"] for r in a.evaluate("() => window.AA.send.receipts()")] == ["v2"]
        assert len(rounds(directory)) == len(sends) == 1


def as_241(tmp_path):
    """The outbox as 2.41 writes it: its rounds name no version."""
    path = tmp_path / "bus" / "sandbox" / "review.ndjson"
    events = [json.loads(line) for line in path.read_text().splitlines()]
    for e in events:
        if e.get("event") == "round_submitted":
            e.pop("version", None)
    path.write_text("".join(json.dumps(e) + "\n" for e in events))


@pytest.mark.parametrize("release", ["this", "2.41"])
@pytest.mark.parametrize("what", ["typed-answer", "note"])
def test_a_retry_after_a_crash_and_a_reissue_is_the_same_send(tmp_path, monkeypatch, crash_before_history, what, release):
    """The new version moves the unsent answer or note to #11's new card, which gives the retry another round id."""
    text = "Durable feedback from before the crash."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        if what == "note":
            answered_and_addressed(directory)
            page.reload(wait_until="networkidle")
            ready(page)
            open_reply(page).fill(text)
        else:
            feedback(page)
            page.locator(CARD).locator('[data-decision-say-ta="question-11"]').fill(text)
        send(page)
        expect(page.locator("#round-confirm-sub")).to_contain_text("try again")
        first, = delivery_ids(tmp_path)
        assert not rounds(directory)
        crash_before_history["down"] = False  # restarted
        if release == "2.41":
            as_241(tmp_path)
        page.locator("#round-cancel-btn").click()
        publish_next(tmp_path, directory, page.url.split("#")[0], True)
        show_newer(page)
        refresh(page)
        sent(page)
        wait_sends(sends, 1)
        assert delivery_ids(tmp_path) == {first} and delivered(tmp_path, text) == 1
        assert [r["version"] for r in rounds(directory)] == ["v1"]
        time.sleep(0.3)
        assert len(sends) == 1


def test_a_retry_after_a_crash_with_new_feedback_sends_the_first_answer_once(tmp_path, monkeypatch, crash_before_history):
    text, later = "Durable answer from before the crash.", "Another note typed before the retry."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        feedback(page)
        page.locator(CARD).locator('[data-decision-say-ta="question-11"]').fill(text)
        send(page)
        expect(page.locator("#round-confirm-sub")).to_contain_text("try again")
        first, = delivery_ids(tmp_path)
        crash_before_history["down"] = False
        page.locator("#round-cancel-btn").click()
        type_gf(page, later)
        sent(page)
        wait_sends(sends, 2)  # the first Send, then the new note
        assert first in delivery_ids(tmp_path) and len(delivery_ids(tmp_path)) == 2
        assert delivered(tmp_path, text) == 1 and delivered(tmp_path, later) == 1
        saved = rounds(directory)
        assert [r["version"] for r in saved] == ["v1", "v1"] and first in [r["id"] for r in saved]
        assert [json.dumps(r["answers"]).count(text) for r in saved if r["id"] == first] == [1]
        expect(page.locator("#send-count")).to_have_text("0")


def test_a_notes_only_send_does_not_read_history(tmp_path, monkeypatch):
    """review-pr252 #7: the recovery scan parsed all of History on every Send once the outbox held a round."""
    import threading

    from agent_annotate import sync_server
    post = """([path, body]) => fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)}).then(r => r.json())"""
    note = lambda text: {"anchor_id": "general:v1", "anchor_label": "General feedback", "text": text, "version": "v1"}  # noqa: E731
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        page.evaluate(post, ["./api/comments", note("First note.")])
        assert page.evaluate(post, ["./api/push-session", {"version": "v1"}])["flagged_count"] == 1
        wait_sends(sends, 1)
        page.evaluate(post, ["./api/comments", note("Second note.")])
        inside, reads = threading.local(), []
        real_push, real_receipts = sync_server.AnnotateHandler._v2_post_push_session, sync_server._receipts

        def push(self, parsed):
            inside.on = True
            try:
                return real_push(self, parsed)
            finally:
                inside.on = False

        def receipts(path):
            if getattr(inside, "on", False):
                reads.append(path)
            return real_receipts(path)
        monkeypatch.setattr(sync_server.AnnotateHandler, "_v2_post_push_session", push)
        monkeypatch.setattr(sync_server, "_receipts", receipts)
        assert page.evaluate(post, ["./api/push-session", {"version": "v1"}])["flagged_count"] == 1
        wait_sends(sends, 2)
        assert reads == []


# ── review-pr252-2: the second fix round ───────────────────────────────

def test_a_send_built_before_a_publication_leaves_another_tabs_newer_answer(tmp_path, monkeypatch):
    """The tab had not heard of v2 when it built its Send; v2 is up when the server reads it."""
    own, theirs = "A confirmed only this old-note text.", "B saved these new-version words without Send."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        feedback(a)
        a.locator(CARD).locator(".decision-btn").first.click()
        a.wait_for_function("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision?.round_pending")
        type_gf(a, own)
        take = held(a, "**/api/rounds/submit*")
        send(a)
        request = take()
        assert request.request.post_data_json["version"] == "v1"
        publish_next(tmp_path, directory, a.url.split("#")[0], True)
        b = second_tab(a)
        feedback(b)
        card = b.locator('#comment-list .citem[data-comment-id]:has(.decision-btn)').first
        cid = card.get_attribute("data-comment-id")
        assert cid != "question-11"
        card.locator('[data-decision-say-ta]').fill(theirs)
        card.locator('[data-note-action="add"]').click()
        b.wait_for_function("id => window.AnnotateDocs.comments().find(c => c.id === id).decision?.round_pending", arg=cid)
        request.continue_()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        saved = rounds(directory)
        assert [r["version"] for r in saved] == ["v1"]
        assert own in json.dumps(saved) and theirs not in json.dumps(saved)
        assert next(c for c in stored(directory) if c["id"] == cid)["decision"]["round_pending"]  # B's to send
        b.context.close()  # its polls would reach the next test's server on this port


def test_an_older_version_send_leaves_a_note_saved_on_its_reissued_card_on_the_way(tmp_path, monkeypatch):
    own, theirs = "A confirms this saved text on v1.", "B saves a follow-up on the reissued v2 card."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (a, directory, _, sends):
        feedback(a)
        a.locator(CARD).locator('[data-decision-say-ta]').fill(own)
        a.locator(CARD).locator('[data-note-action="add"]').click()
        a.wait_for_function("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision?.round_pending")
        take = held(a, "**/api/rounds/submit*")
        send(a)
        request = take()
        publish_next(tmp_path, directory, a.url.split("#")[0], True)  # moves A's answer to #11's new card
        reissued = next(c for c in stored(directory) if c.get("origin_id") == "question-11")
        assert reissued["decision"]["text"] == own
        assert a.request.post(a.url.split("#")[0] + f"api/comments/{reissued['id']}/reply", data={"text": theirs}).ok
        request.continue_()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        saved = rounds(directory)
        assert [r["version"] for r in saved] == ["v1"]
        assert own in json.dumps(saved) and theirs not in json.dumps(saved)
        note, = [r for c in stored(directory) for r in c.get("replies") or [] if r.get("text") == theirs]
        assert note["sent_at"] is None  # it waits for its own Send


@pytest.fixture
def crash_after_history(monkeypatch):
    """The server dies right after History holds the round, before the comment store is saved, and
    refuses Sends until the test restarts it (Chrome re-sends a POST once when its connection drops)."""
    from agent_annotate import sync_server
    real_save, real_submit = review_history.save_round, sync_server.AnnotateHandler._v2_post_rounds_submit
    state = {"down": True, "crashes": 0}

    def save_round(*args, **kwargs):
        real_save(*args, **kwargs)
        if state["down"]:
            state["crashes"] += 1
            raise SystemExit("killed after History")

    def submit(self, parsed):
        if state["down"] and state["crashes"]:
            raise SystemExit("still down")
        return real_submit(self, parsed)
    monkeypatch.setattr(review_history, "save_round", save_round)
    monkeypatch.setattr(sync_server.AnnotateHandler, "_v2_post_rounds_submit", submit)
    return state


def test_a_retry_after_a_crash_after_history_and_a_reissue_is_the_same_send(tmp_path, monkeypatch, crash_after_history):
    text = "Durable answer filed before the crash."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        feedback(page)
        page.locator(CARD).locator('[data-decision-say-ta="question-11"]').fill(text)
        send(page)
        expect(page.locator("#round-confirm-sub")).to_contain_text("try again")
        first, = delivery_ids(tmp_path)
        assert [r["id"] for r in rounds(directory)] == [first]
        crash_after_history["down"] = False  # restarted
        page.locator("#round-cancel-btn").click()
        publish_next(tmp_path, directory, page.url.split("#")[0], True)  # #11 asked again with the answer on it
        show_newer(page)
        refresh(page)
        sent(page)
        wait_sends(sends, 1)
        assert delivery_ids(tmp_path) == {first} and delivered(tmp_path, text) == 1
        assert [r["version"] for r in rounds(directory)] == ["v1"]
        time.sleep(0.3)
        assert len(sends) == 1


def test_a_note_saved_on_the_reissued_card_after_a_crash_goes_as_its_own_send(tmp_path, monkeypatch, crash_before_history):
    text, fresh = "Durable answer from before the crash.", "Fresh note saved after the restart."
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        feedback(page)
        page.locator(CARD).locator('[data-decision-say-ta="question-11"]').fill(text)
        send(page)
        expect(page.locator("#round-confirm-sub")).to_contain_text("try again")
        first, = delivery_ids(tmp_path)
        crash_before_history["down"] = False  # restarted
        page.locator("#round-cancel-btn").click()
        publish_next(tmp_path, directory, page.url.split("#")[0], True)
        show_newer(page)
        refresh(page)
        reissued = next(c for c in stored(directory) if c.get("origin_id") == "question-11")
        assert page.request.post(page.url.split("#")[0] + f"api/comments/{reissued['id']}/reply", data={"text": fresh}).ok
        sent(page)
        wait_sends(sends, 2)  # the first Send's own delivery, then the new note's
        saved = rounds(directory)
        assert [r["version"] for r in saved] == ["v1", "v2"] and saved[0]["id"] == first
        answers = [json.dumps(r["answers"]) for r in saved]
        assert fresh not in answers[0] and fresh in answers[1] and text not in answers[1]
        assert delivered(tmp_path, text) == 1 and delivered(tmp_path, fresh) == 1
