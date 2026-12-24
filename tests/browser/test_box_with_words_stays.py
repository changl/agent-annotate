"""#40118, the rule instead of single cases: a box with the reviewer's words in it, or with the cursor in it, is still
there and to be seen after everything a read can bring. Each place a box can stand, each thing that can happen elsewhere."""

import pytest
from single_page import CHROME, feedback
from test_send_small_fix import N, _agent, _publish, _reviewer, _rounds, _store
from test_send_window_rows import _box, _computers, _open, _polls, _send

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


def _place(page, place, card, width=1440):
    """The box of this question in that place, opened as the reviewer opens it."""
    if place == "window":
        _open(page, width)
        rest = page.locator('#sum-list .sum-rest-hdr[aria-expanded="false"]')
        if not page.locator(f'#sum-list [data-sum-edit="{card}"]').count() and rest.count():
            rest.click()
        page.locator(f'#sum-list [data-sum-edit="{card}"]').click()
        return page.locator(f'#sum-list [data-decision-say-ta="{card}"]')
    if place.startswith("list"):
        box, item = _box(page, card), page.locator(f'#comment-list [data-comment-id="{card}"]')
    else:
        if width < 1024:
            page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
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


# Where the box stands: its distance from the top of the window, and whether it is on the screen there with nothing over it.
PLACE = """el => { const r = el.getBoundingClientRect(), d = el.ownerDocument;
    const f = d.defaultView.frameElement ? d.defaultView.frameElement.getBoundingClientRect().top : 0;
    const s = el.closest('#drawer-body, #sum-list') || d.scrollingElement;
    const end = s.scrollTop < 1 || s.scrollTop > s.scrollHeight - s.clientHeight - 2;
    return [Math.round(r.top + f), d.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === el, end]; }"""


def _moved(box, was):
    """ok while the box is on the screen, about where it was, or as near as the list can scroll."""
    if not box.count():
        return "gone"
    top, on_screen, at_the_end = box.first.evaluate(PLACE)
    return "ok" if on_screen and (abs(top - was) <= NEAR or at_the_end) else f"from {was} to {top}{'' if on_screen else ', out of view'}"


NEAR = 3  # px
SHOWN = """words => {
    const seen = e => e.checkVisibility();
    return [document, document.getElementById('content-frame').contentDocument].some(d =>
      [...d.querySelectorAll('textarea')].some(t => seen(t) && t.value.endsWith(words))
      || [...d.querySelectorAll('[data-typed-lost]')].some(t => seen(t) && t.dataset.text.endsWith(words))); }"""


def _question_cells(base, place):
    """(event, card, what is there before the page opens, what happens elsewhere then) for the box of a question."""
    for n, (event, before, happens) in enumerate(_events(base), 1):
        if place.endswith("note") and event in ("withdrawn", "answered and sent", "answered, not sent"):
            continue  # no answer yet, so no pencil
        def prepare(card, before=before):
            before(card)
            # Another answer that waits: the Send window opens only with one, and in the list Ready to send is there, closed.
            _reviewer(base, f"api/comments/question-{N}/decision", ANSWERED)
        yield event, f"question-{N - n}", prepare, happens  # late ones: a long list stands above them


def run_table(tmp_path, monkeypatch, state, cells, open_box, width=1440):
    """`cells(base)`: see _question_cells; `prepare` may return the id of a card it made. `open_box(page, card)`: the box."""
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        table, pages = {}, []
        for event, card, prepare, happens in cells(base):
            card = prepare(card) or card
            page = computer()
            box = open_box(page, card)
            box.click()
            page.keyboard.press("ControlOrMeta+End")
            if state == "left with words":
                page.keyboard.type(" My own words", delay=5)
            page.wait_for_timeout(600)  # his last press or scroll is over
            if state == "left with words":
                _leave(page)
            was, on_screen, _ = box.first.evaluate(PLACE)
            assert on_screen, event
            happens(card)
            _polls(page, 2)
            table[event, "place"] = _moved(box, was)
            pages.append((event, page, box, box.first.evaluate(PLACE)[0] if box.count() else was))  # the end of the list may have moved it once
        for event, page, box, was in pages:
            _polls(page, 2)
            table[event, "place after the others"] = _moved(box, was)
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
        for event, page, box, was in pages:
            _polls(page, 1)
            table[event, "new version"] = _seen(box, "My own words")
            if page.evaluate("() => window.AA.send.isOpen()"):
                page.locator("#round-cancel-btn").click()
            page.evaluate("() => document.getElementById('aa-fresh').click()")
            page.wait_for_function("() => document.getElementById('content-frame').dataset.version === 'v2'")
            feedback(page)
            # His own Refresh: the words are in a box again, or offered on their card (the document's note editor is not kept).
            try:
                page.wait_for_function(SHOWN, arg="My own words", timeout=8000)
                table[event, "Refresh"] = "ok"
            except playwright.TimeoutError:
                table[event, "Refresh"] = "nowhere to be seen"
        wrong = [f"{event} / {after}: {seen}" for (event, after), seen in table.items() if seen != "ok"]
        assert not wrong, "\n".join(wrong)


STATES = pytest.mark.parametrize("state", ["left with words", "in use and empty"])


@STATES
@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("place, sections", [("list", "closed"), ("list", "open"), ("document", "closed"), ("window", "closed"),
                                             ("list note", "closed"), ("document note", "closed")])
def test_a_box_with_his_words_or_cursor_is_still_there(tmp_path, monkeypatch, place, sections, width, state):
    def open_box(page, card):
        box = _place(page, place, card, width)
        if sections == "closed" and place != "window":
            _close_the_other_sections(page, card)
        return box
    run_table(tmp_path, monkeypatch, state, lambda base: _question_cells(base, place), open_box, width)


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("before", [ANSWERED, LATER], ids=["words", "a choice"])
def test_a_send_from_a_card_whose_answer_was_discarded_elsewhere(tmp_path, monkeypatch, before, width):
    """Only the words typed here go, once, as the answer."""
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, sends):
        _reviewer(base, "api/comments/question-13/decision", before)
        page = computer()
        _box(page, "question-13").click()
        page.keyboard.type("My own words", delay=5)
        page.wait_for_timeout(400)
        _leave(page)
        _reviewer(base, "api/rounds/discard", {})
        _polls(page, 2)
        assert page.evaluate("() => window.AnnotateDocs.findComment('question-13').decision.discarded")
        _send(page, width, sends, 1)
        card = next(c for c in _store(directory) if c["id"] == "question-13")
        assert (card["decision"]["verdict"], card["decision"]["text"]) == ("comment", "My own words")
        assert not card["decision"].get("round_pending")
        last = _rounds(directory)[-1]
        assert [x["text"] for x in last["answers"]] == ["My own words"] == [line["answer"] for line in last["receipt"]]
        assert page.evaluate("() => window.AnnotateDocs.sentRounds()[0].items.map(i => i.answer)") == ["My own words"]
        assert "(1)" in page.locator("#send-note").text_content() and page.locator("#send-count").text_content() == "0"
        _polls(page, 1)
        assert page.locator("#send-count").text_content() == "0" and len(_rounds(directory)) == 1


SCROLLED = "() => Math.round(document.getElementById('drawer-body').scrollTop)"


@pytest.mark.parametrize("why", ["the box is out of view", "he is scrolling"])
def test_the_list_does_not_scroll_when(tmp_path, monkeypatch, why):
    """A question above the box is answered and sent elsewhere: its card leaves the section."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        page = computer()
        box = _place(page, "list", "question-7")  # in the middle: the list can scroll both ways
        box.click()
        page.keyboard.type("My own words", delay=5)
        page.wait_for_timeout(600)
        _leave(page)
        if why == "the box is out of view":
            page.evaluate("() => { document.getElementById('drawer-body').scrollTop += 1400; }")
            page.wait_for_timeout(700)
        else:  # one pixel at a time, back and forth
            page.evaluate("""() => { const b = document.getElementById('drawer-body');
                window.__from = b.scrollTop; let n = 0; window.__scrolls = setInterval(() => { b.scrollTop += ++n % 2 ? -1 : 1; }, 40); }""")
            page.wait_for_timeout(300)
        before = page.evaluate(SCROLLED)
        _reviewer(base, "api/comments/question-1/decision", LATER)
        _reviewer(base, "api/rounds/submit", {})
        _polls(page, 1)
        assert page.locator('#comment-list [data-section="needs"] [data-comment-id="question-1"]').count() == 0
        page.evaluate("() => clearInterval(window.__scrolls)")
        assert abs(page.evaluate(SCROLLED) - before) <= 2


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
