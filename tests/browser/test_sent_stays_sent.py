"""#40123: what was sent never comes back as unsent, in this tab or another one,
and words that differ from what was sent always stay. Real keys, two tabs of one
browser, a small synthetic page."""

from contextlib import contextmanager

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import (
    READS,
    Hold,
    N,
    _agent,
    _card,
    _confirmed,
    _drafts,
    _page,
    _poll,
    _press_send,
    _publish,
    _rounds,
    _store,
    _stored,
    _words,
)

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])


@contextmanager
def _tabs(tmp_path, monkeypatch, width):
    """(open a tab, its directory, the page's address, the sends): the tabs share one browser's storage."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (first, directory, _, sends):
        base = first.url.split("#")[0]
        first.goto("about:blank")
        context = first.context.browser.new_context(viewport={"width": width, "height": 960})
        context.set_default_timeout(15000)

        def tab():
            page = context.new_page()
            page.goto(base, wait_until="networkidle")
            ready(page)
            feedback(page)
            return page
        yield tab, directory, base, sends


def _box(page, n):
    card = _card(page, n)
    if card.locator('[data-action="open-card"]').count():
        card.locator('[data-action="open-card"]').click()
    return card.locator(f'[data-decision-say-ta="question-{n}"]').first


def _type(page, box, text):
    box.click()
    page.keyboard.press("End")
    page.keyboard.type(text, delay=5)


def _add(page, n, text):
    """Words typed and saved: the first are the answer, later ones a note."""
    _type(page, _box(page, n), text)
    _card(page, n).locator('[data-note-action="add"]').click()
    _confirmed(page, n)
    page.wait_for_timeout(300)


def _count(page):
    """The Send number, as the page works it out and as its button shows it."""
    total = page.evaluate("() => window.AnnotateDocs.sendables('review').total")
    label = page.evaluate("() => document.getElementById(innerWidth < 1024 ? 'round-finish-btn' : 'send-btn').textContent")
    digits = "".join(ch for ch in label if ch.isdigit())
    assert int(digits or 0) == total, label
    return total


def _ready_cards(page):
    return page.evaluate("""() => { const out = window.AnnotateDocs.items('review').map(i => i.id);
        document.querySelectorAll('#comment-list .sec[data-section="ready"] .citem').forEach(el => out.push(el.dataset.commentId));
        return [...new Set(out)].sort(); }""")


def _send(page, width, sends, count):
    assert _press_send(page, width) is None
    wait_sends(sends, count)
    page.wait_for_timeout(500)


def _assert_nothing_unsent(page, step):
    assert _ready_cards(page) == [], step
    assert _count(page) == 0, step
    assert page.get_by_text("This card changed while you were typing").count() == 0, step


@WIDTHS
def test_a_send_in_one_tab_shows_as_sent_in_the_other_at_its_next_poll(tmp_path, monkeypatch, width):
    with _tabs(tmp_path, monkeypatch, width) as (tab, directory, base, sends):
        a = tab()
        _add(a, 1, _words(1))
        _card(a, 2).locator('[data-decision-action="custom"][data-option-id="now"]').click()
        _confirmed(a, 2)
        b = tab()
        _add(b, 3, _words(3))
        _add(b, 1, "and tell me when it is out")  # a note on an answered card
        assert _count(b) == 3
        shown = b.evaluate("() => window.AnnotateDocs.comments().length")
        _send(a, width, sends, 1)
        assert _count(a) == 0
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "A new note", "version": "v1"}]})
        _poll(b)
        _assert_nothing_unsent(b, "the other tab")
        _assert_nothing_unsent(a, "the sending tab")
        # Only sent marks moved: the agent's new note still waits for Refresh.
        assert b.evaluate("() => window.AnnotateDocs.comments().length") == shown
        assert len(_rounds(directory)) == 1


@WIDTHS
def test_an_answer_saved_after_the_send_stays_unsent_in_the_other_tab(tmp_path, monkeypatch, width):
    with _tabs(tmp_path, monkeypatch, width) as (tab, _directory, _base, sends):
        a = tab()
        _add(a, 1, _words(1))
        _add(a, 2, _words(2))
        b = tab()
        _send(a, width, sends, 1)
        _add(b, 2, "one more thing on this")  # saved here after the Send, before a poll
        _poll(b)
        assert _ready_cards(b) == ["question-2"]
        assert _count(b) == 1


S1 = "We can take the first part now."
MORE = " And after the review we can ski p"
S2 = "my comments have gone again, so i'm typing them over again. Take the first part, then stop."


@WIDTHS
def test_a_text_saved_as_a_note_and_sent_in_a_joined_answer_never_comes_back(tmp_path, monkeypatch, width):
    """#40117: the retyped text was saved as a note, goes once more in a joined answer,
    and another tab still holds it. The agent then resolves the card."""
    with _tabs(tmp_path, monkeypatch, width) as (tab, directory, base, sends):
        a = tab()
        _add(a, 1, S1)
        _type(a, _box(a, 1), S2)
        b = tab()  # opened now, it holds the text for good
        card = _card(a, 1)
        card.locator('[data-note-action="edit"][data-key="decision"]').click()
        _type(a, card.locator("[data-note-edit]"), MORE)
        held = Hold(a, READS)  # the read after the save is slow
        card.locator('[data-note-action="save"]').click()
        held.wait()
        card.locator('[data-note-action="add"]').click()
        a.wait_for_timeout(600)
        held.release()
        a.wait_for_timeout(1500)
        c = _stored(directory, 1)
        assert c["decision"]["text"] == S1 + MORE
        assert [r["text"] for r in c["replies"]].count(S2) == 1
        assert "say:question-1" not in _drafts(a), "the saved note is not put back in its box"
        _type(a, _box(a, 1), S2)  # typed again, as he did
        card.locator('[data-decision-action="change"]').first.click()
        card.locator('[data-options] [data-decision-action="comment"]').click()
        a.wait_for_timeout(1500)
        assert _stored(directory, 1)["decision"]["text"] == S1 + MORE + "\n\n" + S2
        _send(a, width, sends, 1)
        for page in (a, b):
            _poll(page)
            _assert_nothing_unsent(page, "after the Send")
        _agent(base, "api/comments/question-1", {"status": "resolved_in_version", "resolved_in_version": "v1",
                                                 "resolution_anchor_id": "s:checks"}, method="PUT")
        _publish(tmp_path, directory, base, "v2", numbers=set(range(2, N + 1)))
        for page in (a, b):
            _poll(page)
            _assert_nothing_unsent(page, "after the new version")
            page.reload(wait_until="networkidle")
            ready(page)
            feedback(page)
            _assert_nothing_unsent(page, "after a reload")
        texts = [r["text"] for r in _stored(directory, 1)["replies"]]
        assert texts.count(S2) == 1 and len(_rounds(directory)) == 1


@WIDTHS
def test_new_words_after_the_send_stay_are_counted_and_go_once(tmp_path, monkeypatch, width):
    with _tabs(tmp_path, monkeypatch, width) as (tab, directory, _base, sends):
        a = tab()
        _add(a, 1, S1)
        b = tab()
        _send(a, width, sends, 1)
        later = S1[:-1] + "!"  # one character differs
        _type(b, _box(b, 1), later)
        for _ in range(2):
            _poll(b)
            assert _box(b, 1).input_value() == later
            assert _count(b) == 1 and _ready_cards(b) == ["question-1"]
        _send(b, width, sends, 2)
        assert [r["text"] for r in _stored(directory, 1)["replies"]].count(later) == 1
        for page in (a, b):
            _poll(page)
            _assert_nothing_unsent(page, "after the second Send")


@WIDTHS
def test_the_same_words_on_a_question_that_is_asked_again_are_new(tmp_path, monkeypatch, width):
    """An open question takes any answer, also one given before on an earlier copy with other options."""
    again = {1: lambda r: dict(r, prompt="Ship the alpha part to everyone?")}
    with _tabs(tmp_path, monkeypatch, width) as (tab, directory, base, sends):
        a = tab()
        _add(a, 1, "yes")
        _send(a, width, sends, 1)
        _publish(tmp_path, directory, base, "v2", changed=again)
        fresh = next(c["id"] for c in _store(directory) if c.get("number") == 1 and c["version"] == "v2")
        b = tab()
        box = b.locator(f'#comment-list [data-decision-say-ta="{fresh}"]').first
        _type(b, box, "yes")
        _poll(b)
        assert box.input_value() == "yes" and _count(b) == 1
        _send(b, width, sends, 2)
        assert next(c for c in _store(directory) if c["id"] == fresh)["decision"]["text"] == "yes"


@WIDTHS
def test_a_reply_and_general_feedback_go_once_and_new_ones_stay(tmp_path, monkeypatch, width):
    with _tabs(tmp_path, monkeypatch, width) as (tab, directory, base, sends):
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "The build is ready.", "version": "v1"}]})
        note = next(c["id"] for c in _store(directory) if c["text"] == "The build is ready.")
        general = lambda: [c["text"] for c in _store(directory) if c["anchor_id"].startswith("general:")]  # noqa: E731
        replies = lambda: [r["text"] for c in _store(directory) if c["id"] == note for r in c.get("replies") or []]  # noqa: E731
        reply = f'#comment-list [data-reply-for="{note}"]'

        def feedback_box(page):
            page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
            page.locator("#round-finish-btn" if width == 390 else "#send-btn").click()
            return page.locator("#sum-gf-ta")

        a = tab()
        _type(a, a.locator(reply).first, "Good, go on.")
        _type(a, feedback_box(a), "All fine so far.")
        a.keyboard.press("Escape")
        feedback(a)
        b = tab()  # opens with both drafts, as the storage has them
        assert _count(b) == 2
        _send(a, width, sends, 1)
        assert general() == ["All fine so far."] and replies() == ["Good, go on."]
        _poll(b)
        _assert_nothing_unsent(b, "the other tab")
        # The same words typed again here are new: they were typed after the Send.
        _type(b, b.locator(reply).first, "Good, go on.")
        _poll(b)
        assert b.locator(reply).first.input_value() == "Good, go on." and _count(b) == 1
        _type(b, feedback_box(b), "One more thing.")
        b.keyboard.press("Escape")
        _poll(b)
        assert _count(b) == 2
        _send(b, width, sends, 2)
        assert sorted(general()) == ["All fine so far.", "One more thing."] and replies() == ["Good, go on."] * 2
        for page in (a, b):
            _poll(page)
            _assert_nothing_unsent(page, "after the second Send")
