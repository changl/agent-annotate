"""#40118, the rule instead of single cases: a box with the reviewer's words in it, or with the cursor in it, is still
there and to be seen after everything a read can bring. Each place a box can stand, each thing that can happen elsewhere."""

import pytest
from single_page import CHROME, feedback
from test_send_small_fix import N, _agent, _publish, _reviewer, _rounds, _store
from test_send_window_rows import _box, _computers, _open, _polls, _send

from agent_annotate import delivery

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


# Looks at the box in every frame from now on. A move counts, unless the list or the document had to: down only at its
# very end, up only at its very top, where nothing can be scrolled any more. The function given back says what counted.
WATCH = """el => { const d = el.ownerDocument, root = el.closest('#comment-list, #sum-list, .drawer-body') || d.body;
    const s = el.closest('.drawer-body') || (!el.closest('#round-confirm') && d.scrollingElement); // the Send window moves itself: no excuse there
    const key = ['data-note-edit', 'data-strip-say', 'data-decision-say-ta', 'data-reply-for', 'data-edit-for'].find(k => el.hasAttribute(k));
    const box = () => root.querySelector(key ? 'textarea[' + key + '="' + CSS.escape(el.getAttribute(key)) + '"]' : '#' + el.id);
    const topOf = b => Math.round(b.getBoundingClientRect().top), moves = [];
    let last = topOf(el), on = true;
    const look = () => { const b = box(), y = b && b.getClientRects().length ? topOf(b) : null;
      if (y === null) { if (last !== null) moves.push('gone'); }
      else if (last !== null && Math.abs(y - last) > 3 && !(s && (y > last ? s.scrollTop > s.scrollHeight - s.clientHeight - 2 : s.scrollTop < 1))) moves.push('from ' + last + ' to ' + y);
      last = y;
      if (on) window.top.requestAnimationFrame(look); };
    look();
    window.top.__moves = stop => { on = !stop; const b = box(), r = b && b.getBoundingClientRect();
      const seen = !!r && d.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b;
      return moves.concat(seen ? [] : ['out of view']).join(', ') || 'ok'; }; }"""


def _moves(page, stop=False):
    return page.evaluate("stop => window.__moves(stop)", stop)


# Every place on the page where these words stand and can be seen, if need be after scrolling there: Refresh does not keep
# the place in the list.
SHOWN = """words => {
    const places = { 'textarea': 'in a box', '[data-typed-lost]': 'on its card', '.gf-preview': 'in the folded row', '.kept-draft p': 'above the list' };
    return [document, document.getElementById('content-frame').contentDocument].flatMap(d => Object.entries(places).flatMap(([css, name]) =>
      [...d.querySelectorAll(css)].filter(e => e.checkVisibility() && (e.dataset.text || e.value || e.textContent).includes(words)).map(e => {
        e.scrollIntoView({ block: 'center', behavior: 'instant' });
        const r = e.getBoundingClientRect(), at = d.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 20));
        return name + (e.contains(at) ? '' : ', not to be seen'); }))); }"""
IN_PLACE = ("in a box", "on its card")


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


def run_table(tmp_path, monkeypatch, state, cells, open_box, width=1440, also=None):
    """`cells(base)`: see _question_cells; `prepare` may return the id of a card it made. `open_box(page, card)`: the box.
    `also`: event → the one other place where its words may stand after Refresh."""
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
            box.first.evaluate(WATCH)
            assert _moves(page) == "ok", event  # it is on the screen to begin with
            happens(card)
            _polls(page, 2)
            table[event, "place"] = _moves(page)
            pages.append((event, page, box))
        for event, page, box in pages:
            _polls(page, 2)
            table[event, "place after the others"] = _moves(page, stop=True)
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
        for event, page, box in pages:
            _polls(page, 1)
            table[event, "new version"] = _seen(box, "My own words")
            if page.evaluate("() => window.AA.send.isOpen()"):
                page.locator("#round-cancel-btn").click()
            page.evaluate("() => document.getElementById('aa-fresh').click()")
            page.wait_for_function("() => document.getElementById('content-frame').dataset.version === 'v2'")
            feedback(page)
            # His own Refresh: the words are in a box again, or offered on their card (the document's note editor is not kept).
            right = [*IN_PLACE, (also or {}).get(event)]
            try:
                page.wait_for_function(f"([words, right]) => ({SHOWN})(words).some(p => right.includes(p))", arg=["My own words", right], timeout=30000)  # a busy Mac needs longer than a few seconds
                table[event, "Refresh"] = "ok"
            except playwright.TimeoutError:
                table[event, "Refresh"] = "; ".join(page.evaluate(SHOWN, "My own words")) or "nowhere to be seen"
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
        playwright.expect(page.locator("#send-count")).to_have_text("0", timeout=5000)
        assert "(1)" in page.locator("#send-note").text_content() and page.locator("#send-count").text_content() == "0"
        _polls(page, 1)
        playwright.expect(page.locator("#send-count")).to_have_text("0", timeout=5000)
        assert page.locator("#send-count").text_content() == "0" and len(_rounds(directory)) == 1


# In every frame: where the first two cards in view stand on the screen. Each place once, as [first, second].
IN_VIEW = """() => { const edge = document.getElementById('drawer-body').getBoundingClientRect(), at = id => document.querySelector('#comment-list [data-comment-id="' + id + '"]');
    const rect = id => at(id).getBoundingClientRect(), all = [...document.querySelectorAll('#comment-list [data-comment-id]')].map(e => e.dataset.commentId);
    const ids = all.filter(id => rect(id).bottom > edge.top && rect(id).top < edge.bottom).slice(0, 2), places = window.__places = [];
    const look = () => { const now = ids.map(id => at(id) ? Math.round(rect(id).top) : null); if (now.join() !== String(places.at(-1))) places.push(now); requestAnimationFrame(look); };
    look();
    return { ids, above: ['question-1', 'question-7', 'question-8'].filter(id => rect(id).bottom <= edge.top) }; }"""


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_the_cards_in_view_stay_when_the_box_is_out_of_view(tmp_path, monkeypatch, width):
    """Questions are answered and sent elsewhere and leave the section: one above the box, then one between the box and
    the view. What he looks at stays, and the box with his words does not pull the list to itself."""
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        page = computer()
        box = _place(page, "list", "question-7", width)  # in the middle: the list can scroll both ways
        box.click()
        page.keyboard.type("My own words", delay=5)
        _leave(page)
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop += 1400; }")
        page.wait_for_timeout(300)
        seen = page.evaluate(IN_VIEW)
        assert len(seen["ids"]) == 2 and seen["above"] == ["question-1", "question-7", "question-8"], seen
        for card in ("question-1", "question-8"):
            _reviewer(base, f"api/comments/{card}/decision", LATER)
            _reviewer(base, "api/rounds/submit", {})
            _polls(page, 1)
            playwright.expect(page.locator(f'#comment-list [data-section="needs"] [data-comment-id="{card}"]')).to_have_count(0)
            page.wait_for_timeout(300)
        places = page.evaluate("() => window.__places")
        assert all(abs(y - was) <= 2 for now in places for y, was in zip(now, places[0])), (seen, places)


# In every frame: how far the box and the next card after it went since the last one, on the screen.
FRAMES = """([where, id]) => { const doc = where === 'list' ? document : document.getElementById('content-frame').contentDocument;
    const attr = where === 'list' ? 'data-comment-id' : 'data-strip-item', root = where === 'list' ? document.getElementById('comment-list') : doc;
    const at = i => root.querySelector('[' + attr + '="question-' + i + '"]');
    const tops = () => [at(id).querySelector('textarea'), at(id + 1)].map(e => e.getBoundingClientRect().top), steps = window.__steps = [];
    let last = tops();
    const look = () => { const now = tops(); if (now.some((y, i) => Math.abs(y - last[i]) >= 1)) steps.push(now.map((y, i) => Math.round(y - last[i]))); last = now; requestAnimationFrame(look); };
    requestAnimationFrame(look); }"""


@pytest.mark.parametrize("wheel, place", [("list", "list"), ("document", "document"), ("document", "list")],
                         ids=["in the list", "in the document", "in the document, box in the list"])
def test_only_the_wheel_moves_the_box(tmp_path, monkeypatch, wheel, place):
    """Review 21: reads land while he scrolls. The box and the card after it go where the wheel takes them, and only there."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        page = computer()
        box = _place(page, place, "question-7")
        box.click()
        page.keyboard.type("My own words", delay=5)
        page.wait_for_timeout(500)
        _leave(page)
        _polls(page, 1)
        page.evaluate(FRAMES, [place, 7])
        area = page.locator("#drawer-body" if wheel == "list" else "#content-frame").bounding_box()
        page.mouse.move(area["x"] + area["width"] / 2, area["y"] + area["height"] / 2)
        for n in range(30):  # 6 px each, about a second and a half; the reads come in the middle
            page.mouse.wheel(0, 6 if n < 15 else -6)
            page.wait_for_timeout(40)
            if n in (6, 20):
                _reviewer(base, f"api/comments/question-{1 if n == 6 else 2}/decision", LATER)
                _reviewer(base, "api/rounds/submit", {})
                page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
        page.wait_for_timeout(1200)
        assert page.evaluate("() => ['question-1', 'question-2'].every(id => window.AnnotateDocs.findComment(id).decision)")  # both were read
        steps = page.evaluate("() => window.__steps")
        if wheel != place:
            assert steps == []
            return
        turn = next(i for i, (box_by, _) in enumerate(steps) if box_by > 0)
        assert all(a <= 0 and b <= 0 for a, b in steps[:turn]) and all(a >= 0 and b >= 0 for a, b in steps[turn:]), steps  # never backwards
        assert max(abs(y) for step in steps for y in step) <= 60, steps  # no jump: a card above is hundreds of px high
        assert abs(sum(step[0] for step in steps)) <= 3 and abs(sum(step[1] for step in steps)) <= 3, steps  # as far back as forth


@pytest.mark.parametrize("place", ["list", "document", "window"])
def test_a_read_right_after_a_press_holds_the_box(tmp_path, monkeypatch, place):
    """Review 21: More actions on the card, then a read that moves the card (list), or cards above it, changes."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        for card in ("question-12", f"question-{N}"):
            _reviewer(base, f"api/comments/{card}/decision", ANSWERED)
        page = computer()
        box = _place(page, place, "question-12")
        box.click()
        page.keyboard.type(" My own words", delay=5)
        page.wait_for_timeout(600)
        _leave(page)
        box.evaluate(WATCH)
        _reviewer(base, "api/rounds/discard", {})
        press = {"list": """() => document.querySelector('#comment-list [data-comment-id="question-12"] [data-action="menu"]').click()""",
                 "document": """() => { const card = document.getElementById('content-frame').contentDocument.querySelector('[data-strip-item="question-12"]');
                     card.addEventListener('click', e => e.stopPropagation(), { capture: true, once: true });  // pressed, but nothing is saved
                     card.querySelector('[data-note-action="add"]').click(); }""",
                 "window": """() => document.querySelector('#sum-list [data-sum-rest]').click()"""}[place]
        page.evaluate("() => { (" + press + ")(); document.dispatchEvent(new Event('visibilitychange')); }")
        page.wait_for_function("() => window.AnnotateDocs.findComment('question-12').decision.discarded")
        page.wait_for_timeout(700)
        assert _moves(page) == "ok"


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_a_long_general_feedback_above_the_row_moves_nothing(tmp_path, monkeypatch, width):
    """Review 21: that box got its height a frame after the draw, and the row slid down."""
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        _reviewer(base, f"api/comments/question-{N}/decision", ANSWERED)
        page = computer()
        box = _place(page, "window", "question-5", width)
        page.locator("#sum-gf-ta").fill("\n".join(f"General line {n}" for n in range(8)))
        box.click()
        page.wait_for_timeout(600)
        page.evaluate("() => { const s = document.getElementById('sum-list'); s.scrollTop -= 60; }")  # room to scroll both ways
        page.wait_for_timeout(600)
        box.evaluate(WATCH)
        assert _moves(page) == "ok"
        _reviewer(base, "api/comments/question-2/decision", ANSWERED)
        _polls(page, 2)
        playwright.expect(page.locator("#sum-send-n")).to_have_text("3", timeout=5000)
        assert page.locator("#sum-send-n").text_content() == "3" and page.locator("#sum-gf-ta").evaluate("t => t.offsetHeight") > 70
        assert _moves(page) == "ok"
        page.keyboard.type("typed on", delay=5)
        assert box.input_value() == "typed on"


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("place", ["list", "document"])
def test_a_receipt_that_comes_late_moves_nothing(tmp_path, monkeypatch, place, width):
    """On a phone "Waiting for the agent" takes a line more than "Sent". It changes by itself, after the cards were read."""
    real, late = delivery.delivery_status, [True]

    def status(*args):
        got = real(*args)
        for receipt in [got["latest"] or {}, *got.get("deliveries", [])] if late[0] else []:
            receipt["delivered"] = False
        return got
    monkeypatch.setattr(delivery, "delivery_status", status)
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        for card in ("question-10", "question-9"):
            _reviewer(base, f"api/comments/{card}/decision", LATER)
        _reviewer(base, "api/rounds/submit", {})
        page = computer()
        box = _place(page, place, "question-10", width)
        box.click()
        page.keyboard.type("My own words", delay=5)
        page.wait_for_timeout(600)
        _leave(page)
        box.evaluate(WATCH)
        assert _moves(page) == "ok"
        word = box.locator("xpath=ancestor::*[@data-comment-id or @data-strip-item][1]").locator("[data-delivery-ids]").first
        assert word.text_content() == "Waiting for the agent"
        late[0] = False
        _polls(page, 2)
        assert word.text_content() == "Sent"
        assert _moves(page) == "ok"


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("place", ["list", "document", "window"])
def test_the_line_answered_elsewhere_moves_nothing_while_he_types(tmp_path, monkeypatch, place, width):
    """His words in the box and the cursor too: the card is not drawn again, a line comes above the box."""
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        _reviewer(base, f"api/comments/question-{N}/decision", ANSWERED)
        page = computer()
        box = _place(page, place, "question-10", width)
        box.click()
        page.keyboard.type("My own words", delay=5)
        page.wait_for_timeout(600)
        box.evaluate(WATCH)
        assert _moves(page) == "ok"
        _reviewer(base, "api/comments/question-10/decision", LATER)
        _reviewer(base, "api/rounds/submit", {})
        _polls(page, 2)
        assert _moves(page) == "ok"
        page.keyboard.type(" and on", delay=5)
        assert box.input_value() == "My own words and on"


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
