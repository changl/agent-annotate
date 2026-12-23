"""em5q repair 2 (#40059): every save and every Send ends, and stores his words once.

A Send with only comments goes out as a push: it stalls, loses its answer or fails every
try. Each kind of save loses its answer and is saved again; a save never answers and Send
follows; the same words are sent twice on purpose. Counts: stored replies, revisions,
rounds and outbox events, and the exact words.
"""

import json

import pytest
from single_page import feedback
from test_keep_drafts import POP, REPLY, SAY, SLOW_POSTS, _directory, _drafts, _reply, _say
from test_saved_answer_stays import CARD, _answer, _session
from test_send_first_time import NET, _outbox, _q11, _rounds, _send, _sent, _store

playwright = pytest.importorskip("playwright.sync_api")

REAL = "() => { window.fetch = window.__realFetch || window.fetch; }"
# The first matching POST reaches the server, but its answer never comes (until the page gives up).
HANG = """([pattern]) => {
    const real = window.__realFetch || (window.__realFetch = window.fetch);
    const re = new RegExp(pattern); let first = true;
    window.fetch = async (u, o) => {
        if (!(first && o && o.method && o.method !== 'GET' && re.test(String(u)))) return real(u, o);
        first = false;
        await real(u, o);
        return new Promise((_, no) => o.signal && o.signal.addEventListener('abort', () => no(o.signal.reason)));
    };
}"""
DECISION = r"/api/comments/question-11/decision"


def _replies(directory, path=("s:checks:p1", 0)):
    return [r["text"] for r in _store(directory)["anchors"][path[0]][path[1]].get("replies", [])]


def _comment_only(page):
    """An open comment of his with new activity: a Send carries it as a push, with no round."""
    _reply(page).fill(REPLY)
    page.locator('[data-action="reply"][data-id="reply-card"]').click()
    page.wait_for_function("() => !document.querySelector('#comment-list .thread-reply.is-pending')")
    page.wait_for_timeout(300)


def _pushed_once(directory, tmp_path):
    """One outbox event, one recorded Send, and the reply in it exactly once."""
    assert len(_outbox(tmp_path)) == 1, _outbox(tmp_path)
    assert _replies(directory).count(REPLY) == 1
    assert _store(directory)["anchors"]["s:checks:p1"][0].get("flagged_at")
    rounds = _rounds(directory)
    assert len(rounds) == 1 and json.dumps(rounds[0]["answers"], ensure_ascii=False).count(REPLY) == 1, rounds


# ── E1: a Send with only comments ──────────────────────────────────────────
@pytest.mark.parametrize("trouble", ["stall", "lose"])
def test_a_comment_only_send_that_stalls_or_loses_its_answer_goes_once(tmp_path, trouble):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _comment_only(page)
        page.evaluate("t => { window.__net.round = t; }", trouble)
        _send(page)
        _sent(page, timeout=25000)
        assert page.evaluate("() => window.__net.rounds") == 2
        _pushed_once(directory, tmp_path)
        assert "Failed" not in page.locator("#send-note").inner_text()


def test_a_comment_only_send_that_fails_every_try_says_so_and_keeps_it(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _comment_only(page)
        page.evaluate("() => { window.__net.round = 'fail'; }")
        _send(page)
        playwright.expect(page.locator("#round-confirm-sub")).to_have_text("Failed to submit — try again.", timeout=10000)
        assert page.evaluate("() => window.__net.rounds") == 3 and _outbox(tmp_path) == []
        assert page.locator("#round-submit-btn").is_enabled()
        page.evaluate("() => { window.__net.round = null; }")
        page.locator("#round-submit-btn").click()
        _sent(page)
        _pushed_once(directory, tmp_path)


# ── E2: a save whose answer is lost, saved again ───────────────────────────
@pytest.mark.parametrize("how", ["choice", "words"])
def test_an_answer_whose_answer_was_lost_saved_again_is_stored_once(tmp_path, how):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        page.evaluate(SLOW_POSTS, [DECISION, 100, "lose"])
        _say(page).fill(SAY)
        _answer(page, how)
        page.locator(CARD).locator(".decision-feedback.is-error").wait_for()
        page.evaluate(REAL)
        _answer(page, how)
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision; return d && !d.pending; }")
        page.wait_for_timeout(500)
        card = _q11(directory)
        assert not card.get("decision_history"), card.get("decision_history")
        assert len(card["replies"]) == 1 and json.dumps(card["replies"]).count(SAY) == 1
        assert SAY in card["decision"]["text"]


def test_a_reply_whose_answer_was_lost_saved_again_is_stored_once(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        page.evaluate(SLOW_POSTS, [r"/api/comments/reply-card/reply", 100, "lose"])
        _reply(page).fill(REPLY)
        page.locator('[data-action="reply"][data-id="reply-card"]').click()
        page.wait_for_function("() => !document.querySelector('#comment-list .thread-reply.is-pending')")
        page.wait_for_timeout(500)
        page.evaluate(REAL)
        if _reply(page).input_value().strip():
            page.locator('[data-action="reply"][data-id="reply-card"]').click()
            page.wait_for_timeout(800)
        assert _replies(directory).count(REPLY) == 1


def test_a_new_comment_whose_answer_was_lost_saved_again_is_made_once(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        frame = page.frame_locator("#content-frame")
        page.evaluate(SLOW_POSTS, [r"/api/comments(\?|$)", 100, "lose"])
        frame.locator('[data-anchor-id="s:checks"] h2').click(position={"x": 10, "y": 5})
        page.locator("#pop-ta").fill(POP)
        page.locator("#pop-save").click()
        page.wait_for_timeout(800)
        page.evaluate(REAL)
        if page.locator("#popover.vis").count() and page.locator("#pop-ta").input_value().strip():
            page.locator("#pop-save").click()
            page.wait_for_timeout(800)
        assert [c["text"] for c in _store(directory)["anchors"].get("s:checks", [])].count(POP) == 1


def test_an_edit_whose_answer_was_lost_saved_again_is_applied_once(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        card = page.locator("#comment-list [data-comment-id='reply-card']")
        card.locator('[data-action="menu"]').click()
        card.locator('[data-action="edit"]').click()
        page.locator("#comment-list .edit-ta").fill("Did both builds pass on both machines?")
        page.evaluate(SLOW_POSTS, [r"/api/comments/reply-card(\?|$)", 100, "lose"])
        page.locator('#comment-list [data-action="edit-save"]').click()
        page.wait_for_timeout(800)
        page.evaluate(REAL)
        if page.locator('#comment-list [data-action="edit-save"]').count():
            page.locator('#comment-list [data-action="edit-save"]').click()
            page.wait_for_timeout(800)
        assert _store(directory)["anchors"]["s:checks:p1"][0]["text"] == "Did both builds pass on both machines?"
        bus = tmp_path / "bus" / "items-model.ndjson"
        updates = [e for e in map(json.loads, bus.read_text().splitlines())
                   if e.get("event") == "comment_updated" and e.get("comment_id") == "reply-card"]
        assert len(updates) == 1, updates


def test_a_save_that_never_answers_then_send_stores_the_words_once(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        page.evaluate(HANG, [DECISION])
        _say(page).fill(SAY)
        _answer(page, "choice")
        page.wait_for_timeout(300)
        _send(page)
        _sent(page, timeout=40000)
        page.wait_for_timeout(500)
        card = _q11(directory)
        assert not card.get("decision_history"), card.get("decision_history")
        assert json.dumps(card["replies"]).count(SAY) == 1, card["replies"]
        rounds = _rounds(directory)
        assert len(rounds) == 1 and json.dumps(rounds[0]["answers"]).count(SAY) == 1 and len(_outbox(tmp_path)) == 1
        shown = page.evaluate("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision")
        assert shown and not shown.get("pending")


def test_the_same_words_sent_twice_on_purpose_are_both_kept(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        for _ in range(2):
            _reply(page).fill("yes")
            page.locator('[data-action="reply"][data-id="reply-card"]').click()
            page.wait_for_function("() => !document.querySelector('#comment-list .thread-reply.is-pending')")
            page.wait_for_timeout(300)
        assert _replies(directory).count("yes") == 2


# ── E3: a save that fails for good ─────────────────────────────────────────
def test_a_save_that_fails_keeps_the_words_and_says_which_choice_was_not_saved(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        page.evaluate(SLOW_POSTS, [DECISION, 100, "fail"])
        _say(page).fill(SAY)
        label = page.locator(CARD).locator('[data-decision-action="custom"]').first.get_attribute("data-option-label")
        _answer(page, "choice")
        error = page.locator(CARD).locator(".decision-feedback.is-error")
        error.wait_for()
        # G2 (part G): not confirmed, so it says it goes with the next Send, words included.
        assert label and label in error.inner_text() and "with the words in the box" in error.inner_text()
        assert "next Send" in error.inner_text()
        assert _say(page).first.input_value() == SAY and _drafts(page).get("say:question-11") == SAY
        assert not _q11(directory).get("decision")


# ── B2, driven: the document's own note-edit box ───────────────────────────
def test_the_documents_note_edit_keeps_words_typed_after_save(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill("First words")
        _answer(page, "words")
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision; return d && !d.pending; }")
        page.wait_for_timeout(800)
        strip = page.frame_locator("#content-frame").locator('[data-strip-item="question-11"]')
        opener = strip.locator('[data-decision-action="unfold"]')
        if opener.count():
            opener.first.evaluate("b => b.click()")  # the folded row is drawn off screen in the headless frame
        edit = strip.locator('[data-note-action="edit"][data-key="decision"]')
        edit.scroll_into_view_if_needed()
        edit.click()
        box = strip.locator('[data-note-edit][data-key="decision"]')
        box.fill("Second words")
        page.frames[1].evaluate(SLOW_POSTS, [DECISION, 1500, "ok"])
        strip.locator('[data-note-action="save"][data-key="decision"]').click()
        box.press("End")
        box.press_sequentially(" and third")
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision; return d.text === 'Second words' && !d.pending; }")
        page.wait_for_timeout(500)
        assert strip.locator('[data-note-edit][data-key="decision"]').input_value() == "Second words and third"
        assert _q11(directory)["decision"]["text"] == "Second words"
