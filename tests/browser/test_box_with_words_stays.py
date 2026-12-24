"""#40118, the rule instead of single cases: a box with the reviewer's words in it, or with the cursor in it, is still
there and to be seen after everything a read can bring. Each place a box can stand, each thing that can happen elsewhere."""

import pytest
from single_page import CHROME
from test_send_small_fix import N, _agent, _publish, _reviewer
from test_send_window_rows import _box, _computers, _open, _polls

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

ANSWERED = {"verdict": "comment", "text": "First words", "defer_push": True}
LATER = {"verdict": "accept", "defer_push": True}


# What happens elsewhere, in this order, each on a question of its own: a discard and a Send take every answer that waits.
# (name, what is on the question before the page opens, what happens to it then)
def _events(base):
    def decide(card, body):
        _reviewer(base, f"api/comments/{card}/decision", body)

    def submit():
        _reviewer(base, "api/rounds/submit", {})

    def sent_before(card):
        decide(card, ANSWERED)
        submit()

    return [
        ("discarded", lambda c: decide(c, ANSWERED), lambda c: _reviewer(base, "api/rounds/discard", {})),
        ("sent", lambda c: decide(c, ANSWERED), lambda c: submit()),
        ("answered and sent", lambda c: None, lambda c: (decide(c, LATER), submit())),
        ("another answer sent", sent_before, lambda c: (decide(c, LATER), submit())),
        ("a note there", sent_before, lambda c: _reviewer(base, f"api/comments/{c}/reply", {"text": "Noted elsewhere"})),
        ("a note sent there", sent_before, lambda c: (_reviewer(base, f"api/comments/{c}/reply", {"text": "Noted elsewhere"}), submit())),
        ("withdrawn", lambda c: None, lambda c: _agent(base, f"api/comments/{c}", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")),
        ("answered, not sent", lambda c: None, lambda c: decide(c, LATER)),
    ]


def _place(page, place, card):
    """The box of this question in that place, opened as the reviewer opens it."""
    if place == "window":
        _open(page, 1440)
        rest = page.locator('#sum-list .sum-rest-hdr[aria-expanded="false"]')
        if not page.locator(f'#sum-list [data-sum-edit="{card}"]').count() and rest.count():
            rest.click()
        page.locator(f'#sum-list [data-sum-edit="{card}"]').click()
        return page.locator(f'#sum-list [data-decision-say-ta="{card}"]')
    if place.startswith("list"):
        box, item = _box(page, card), page.locator(f'#comment-list [data-comment-id="{card}"]')
    else:
        item = page.frame_locator("#content-frame").locator(f'[data-strip-item="{card}"]')
        if item.locator('[data-decision-action="unfold"]').count():
            item.locator('[data-decision-action="unfold"]').click()
        box = item.locator(f'textarea[data-strip-say="{card}"]')
    if place.endswith("note"):
        item.locator('[data-note-action="edit"][data-key="decision"]').click()
        return item.locator("[data-note-edit]")
    return box


def _close_the_other_sections(page, card):
    page.evaluate("""id => { for (const other of ['needs', 'later', 'ready', 'waiting', 'done', 'earlier', 'archived']) {
        const b = document.querySelector('#comment-list [data-section-toggle="' + other + '"]');
        if (b && b.getAttribute('aria-expanded') === 'true' && !b.closest('.sec').querySelector('[data-comment-id="' + id + '"]')) b.click();
    } }""", card)


def _leave(page):
    page.evaluate("() => { document.activeElement?.blur(); document.getElementById('content-frame').contentDocument.activeElement?.blur(); }")


def _seen(box, text):
    return "gone" if not box.count() else "hidden" if not box.first.is_visible() else "ok" if box.first.input_value().endswith(text) else box.first.input_value()


SHOWN = """words => {
    const seen = e => e.checkVisibility();
    return [document, document.getElementById('content-frame').contentDocument].some(d =>
      [...d.querySelectorAll('textarea')].some(t => seen(t) && t.value.endsWith(words))
      || [...d.querySelectorAll('[data-typed-lost]')].some(t => seen(t) && t.dataset.text.endsWith(words))); }"""


@pytest.mark.parametrize("state", ["left with words", "in use and empty"])
@pytest.mark.parametrize("place, sections", [("list", "closed"), ("list", "open"), ("document", "closed"), ("window", "closed"),
                                             ("list note", "closed"), ("document note", "closed")])
def test_a_box_with_his_words_or_cursor_is_still_there(tmp_path, monkeypatch, place, sections, state):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        table, pages = {}, []
        for n, (event, before, happens) in enumerate(_events(base), 1):
            card = f"question-{n}"
            if place.endswith("note") and event in ("withdrawn", "answered and sent", "answered, not sent"):
                continue  # no answer yet, so no pencil
            before(card)
            if place == "window":  # it opens only with something to send
                _reviewer(base, f"api/comments/question-{N}/decision", ANSWERED)
            page = computer()
            box = _place(page, place, card)
            if sections == "closed" and place != "window":
                _close_the_other_sections(page, card)
            box.click()
            page.keyboard.press("ControlOrMeta+End")
            if state == "left with words":
                page.keyboard.type(" My own words", delay=5)
                page.wait_for_timeout(400)
                _leave(page)
            happens(card)
            pages.append((event, card, page, box))
        for event, _card, page, box in pages:
            _polls(page, 2)
            if state == "in use and empty":
                page.keyboard.type(" My own words", delay=5)
                page.wait_for_timeout(400)
                table[event, "typed on"] = _seen(box, "My own words")
                _leave(page)
                _polls(page, 1)
            table[event, "read"] = _seen(box, "My own words")
        withdrawn = 7
        assert _events(base)[withdrawn - 1][0] == "withdrawn"
        _publish(tmp_path, directory, base, "v2", numbers=set(range(1, N + 1)) - {withdrawn})  # the server never asks that one again
        for event, card, page, box in pages:
            _polls(page, 1)
            table[event, "new version"] = _seen(box, "My own words")
            if place == "window":
                page.locator("#round-cancel-btn").click()
            page.locator("#aa-fresh").click()
            page.wait_for_function("() => document.getElementById('content-frame').dataset.version === 'v2'")
            # His own Refresh: the words are in a box again, or offered on their card (the document's note editor is not kept).
            try:
                page.wait_for_function(SHOWN, arg="My own words", timeout=8000)
                table[event, "Refresh"] = "ok"
            except playwright.TimeoutError:
                table[event, "Refresh"] = "nowhere to be seen"
        wrong = [f"{event} / {after}: {seen}" for (event, after), seen in table.items() if seen != "ok"]
        assert not wrong, "\n".join(wrong)


def test_a_withdrawn_question_goes_once_its_empty_box_is_left(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        page = computer()
        box = _place(page, "list", "question-1")
        box.click()
        _agent(base, "api/comments/question-1", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")
        _polls(page, 2)
        assert box.count() == 1
        _leave(page)
        _polls(page, 1)
        assert box.count() == 0
