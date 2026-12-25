"""#40118: a Send from another computer shows on this one without Refresh, by the server's own record of what went,
card by card; the box being typed in is never replaced. Two separate browsers on a small synthetic page."""

import json
import urllib.request

import pytest
from single_page import CHROME
from test_send_small_fix import N, _agent, _publish, _reviewer, _store
from test_send_window_rows import _add, _box, _computers, _count, _polls, _send, _shows

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])


@WIDTHS
def test_everything_sent_on_one_computer_shows_as_sent_on_the_other(tmp_path, monkeypatch, width):
    """An answer in words, a choice and a comment without a question."""
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        _reviewer(base, "api/comments/question-2/decision", {"verdict": "comment", "text": "No, too late", "defer_push": True})
        comment = {"anchor_id": "s:checks", "anchor_label": "Checks", "text": "Which machine was slower?", "version": "v1"}
        urllib.request.urlopen(urllib.request.Request(base + "api/comments", data=json.dumps(comment).encode(),
                                                      headers={"Content-Type": "application/json"}), timeout=10).close()
        b = computer()
        assert _count(b) == "3"
        a.evaluate("() => window.AnnotateDocs.reload()")
        a.wait_for_timeout(500)
        _send(a, width, sends, 1)
        _polls(b)
        for page in (a, b):
            _shows(page, "0")
            assert _count(page) == "0"
            assert page.locator('#comment-list [data-section="ready"] .citem').count() == 0


SAID = "This question was answered in another tab or on another computer."


@pytest.mark.parametrize("place", ["list", "document"])
@WIDTHS
def test_a_page_that_was_open_before_shows_the_answers_that_went_out(tmp_path, monkeypatch, width, place):
    """Both pages are open when the first one answers and sends: the other never had anything unsent on these cards."""
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, _base, sends):
        a, b = computer(), computer()
        b.route("**/api/delivery*", lambda route: route.abort())  # a receipt colours the numbers too, when it comes last
        for page in (a, b):
            assert page.evaluate("() => window.AnnotateDocs.counts('review').needs") == N
        in_document = b.frame_locator("#content-frame")
        if place == "document":
            b.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
            card = in_document.locator('[data-strip-item="question-2"]')
        else:
            _box(b, "question-2")
            card = b.locator('#comment-list [data-comment-id="question-2"]')
        box = card.locator('[data-decision-say-ta="question-2"]')
        box.click()  # he is typing on question 2 all the while
        b.keyboard.type("My own words", delay=10)
        b.wait_for_timeout(500)
        box.evaluate("ta => { ta.dataset.same = '1'; }")
        _add(a, "question-1", "Yes, the green one")
        _box(a, "question-2").fill("No, too late")  # typed only: the Send saves it
        _send(a, width, sends, 1)
        _polls(b)
        for n, text in ((1, "Yes, the green one"), (2, "No, too late")):
            seen = b.evaluate("id => { const d = window.AnnotateDocs.findComment(id).decision; return d && [d.text, !!d.round_pending]; }", f"question-{n}")
            assert seen == [text, False]
        assert b.evaluate("() => window.AnnotateDocs.counts('review').needs") == N - 2
        assert b.locator('#comment-list [data-section="needs"] [data-comment-id="question-1"]').count() == 0
        playwright.expect(b.locator('#comment-list [data-comment-id="question-1"]')).to_contain_text("Yes, the green one")
        assert in_document.locator('[data-strip-item="question-1"] [data-decision-action="custom"]').count() == 0
        # His words and the very box stay, with the cursor, and the card says what happened.
        b.keyboard.type(", and more", delay=10)
        assert box.input_value() == "My own words, and more" and box.get_attribute("data-same") == "1"
        playwright.expect(card).to_contain_text(SAID)
        playwright.expect(card).not_to_contain_text("it counts as your answer")
        assert "is-pending" in card.locator('[data-num-for="question-2"]').first.get_attribute("class")
        _shows(b, "1")
        assert _count(b) == "1"
        # Once he has left it, the card shows the answer that went out, and his words below it as a new note.
        b.evaluate("() => { for (const d of [document, document.getElementById('content-frame').contentDocument]) d.activeElement && d.activeElement.blur(); }")
        _polls(b, 1)
        for text in ("No, too late", SAID):
            playwright.expect(card).to_contain_text(text)
        assert card.locator("[data-answered-elsewhere]").count() == 1
        assert box.input_value() == "My own words, and more"
        _send(b, width, sends, 2)
        c = next(c for c in _store(directory) if c["id"] == "question-2")
        assert c["decision"]["text"] == "No, too late" and [r["text"] for r in c["replies"]][-1] == "My own words, and more"


def test_the_same_words_on_both_computers_are_said_to_be_sent(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, _base, sends):
        a, b = computer(), computer()
        box = _box(b, "question-2")
        box.click()
        b.keyboard.type("No, too late", delay=10)
        b.wait_for_timeout(500)
        _add(a, "question-2", "No, too late")
        _send(a, 1440, sends, 1)
        _polls(b)
        line = b.locator('#comment-list [data-comment-id="question-2"] [data-answered-elsewhere]')
        playwright.expect(line).to_have_text("The same words were already sent from another tab or computer.")
        hint = b.locator('#comment-list [data-say-hint="question-2"]')
        _shows(b, "0")
        assert box.input_value() == "No, too late" and _count(b) == "0" and hint.text_content() == ""
        b.keyboard.type(" for me", delay=10)  # now they are new
        playwright.expect(line).to_have_text(f"{SAID} Your words here are kept and go as a note.")
        assert _count(b) == "1" and hint.text_content() == ""
        box.fill("")
        assert line.count() == 0


def test_an_open_question_of_an_older_version_shows_its_answer_too(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, sends):
        _publish(tmp_path, directory, base, "v2")
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        left = next(c for cards in store["anchors"].values() for c in cards if c["id"] == "question-9")
        store["anchors"]["d:left"] = [{**{k: left[k] for k in ("author", "created_at", "text", "decision_request")}, "id": "left-open",
                                       "anchor_id": "d:left", "number": 90, "version": "v1", "status": "open"}]
        path.write_text(json.dumps(store))
        a, b = computer(), computer()
        _add(a, "left-open", "Still yes")
        _send(a, 1440, sends, 1)
        _polls(b, 3)
        assert b.evaluate("() => window.AnnotateDocs.findComment('left-open').decision?.text") == "Still yes"


# Of the cards drawn now, those whose elements are added, removed or changed in the list from now on.
WATCH = """() => { window.__touched = new Set();
  window.__drawn = new Set([...document.querySelectorAll("#comment-list [data-comment-id]")].map(e => e.dataset.commentId));
  const ids = n => n.nodeType !== 1 ? [] : [n, ...n.querySelectorAll('[data-comment-id]')].map(e => e.dataset.commentId).filter(Boolean);
  new MutationObserver(all => all.forEach(m => {
    [...m.addedNodes, ...m.removedNodes].flatMap(ids).forEach(i => window.__touched.add(i));
    const card = m.target.closest('[data-comment-id]');
    if (card) window.__touched.add(card.dataset.commentId);
  })).observe(document.getElementById('comment-list'), { childList: true, attributes: true, subtree: true }); }"""


def test_answers_from_elsewhere_touch_only_their_own_cards_in_a_long_list(tmp_path, monkeypatch):
    """With 26,000 cards open, drawing or colouring all of them again stopped the page for seconds."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        said = {"id": "d", "verdict": "comment", "text": "Fine.", "by": "reviewer@example.com", "ts": "2026-09-01T10:00:00Z"}
        store["anchors"]["s:old"] = [
            {"id": f"old-{i}", "anchor_id": "s:old", "number": 1000 + i, "version": "v0", "author": "agent:old", "status": "addressed_by_agent",
             "created_at": "2026-09-01T09:00:00Z", "text": "Settled long ago.", "decision": said, "flagged_for_session": True,
             "flagged_at": "2026-09-01T11:00:00Z", "decision_request": {"prompt": f"Old question {i}?"}, "replies": []} for i in range(1000)]
        path.write_text(json.dumps(store))
        meta = json.loads((directory / "current.meta.json").read_text())
        meta["history"] = [{"version": "v0"}, *meta.get("history", [])]
        (directory / "current.meta.json").write_text(json.dumps(meta))
        b = computer()
        # The older cards further down are still to be drawn, as they are for a while after opening.
        b.evaluate("() => { const later = window.setTimeout; window.setTimeout = (f, ...rest) => f.name === 'step' ? 0 : later(f, ...rest); }")
        b.locator('#comment-list [data-section-toggle="earlier"]').click()
        b.wait_for_function("() => !window.AnnotateDocs.store().partial && document.querySelector('#comment-list .earlier-block[data-block]')")
        b.wait_for_timeout(500)
        b.evaluate(WATCH)
        for n in range(1, 11):
            _reviewer(base, f"api/comments/question-{n}/decision", {"verdict": "comment", "text": f"Answer {n}", "defer_push": True})
        _reviewer(base, "api/rounds/submit", {"note": ""})
        _polls(b, 4)
        assert b.evaluate("() => window.AnnotateDocs.counts('review').needs") == N - 10
        for n in range(1, 11):
            playwright.expect(b.locator(f'#comment-list [data-comment-id="question-{n}"]')).to_have_count(1)
        assert b.evaluate("() => [...window.__touched].filter(i => window.__drawn.has(i)).sort()") == sorted(f"question-{n}" for n in range(1, 11))
        order = b.evaluate("() => [...document.querySelectorAll('#comment-list [data-section=\"waiting\"] [data-comment-id]')].map(e => e.dataset.commentId)")
        assert order == [f"question-{n}" for n in range(1, 11)]


def test_a_note_saved_after_the_send_stays_unsent_beside_the_sent_answer(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, _base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        b = computer()
        _send(a, 1440, sends, 1)
        _add(a, "question-1", "And the lamp too")
        _polls(b)
        card = b.evaluate("() => { const c = window.AnnotateDocs.findComment('question-1'); return [!!c.decision.round_pending, c.replies.filter(r => r.sent_at === null).map(r => r.text)]; }")
        assert card == [False, ["And the lamp too"]]
        _shows(b, "1")
        assert _count(b) == "1"


@WIDTHS
def test_an_older_question_turns_to_sent_although_the_short_list_drops_it(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, sends):
        _add(computer(), "question-1", "Yes, the green one")
        _publish(tmp_path, directory, base, "v2", numbers=set(range(2, N + 1)))
        a = computer()
        b = computer()
        assert _count(b) == "1"
        _send(a, width, sends, 1)
        _polls(b, 3)
        _shows(b, "0")
        assert _count(b) == "0"
        assert not b.evaluate("() => window.AnnotateDocs.findComment('question-1').decision.round_pending")


@pytest.mark.parametrize("card", ["question-1", "question-3"], ids=["its-own-card", "another-card"])
@pytest.mark.parametrize("place, width", [("list", 1440), ("document", 1440), ("list", 390), ("document", 390)],
                         ids=["list-desk", "document-desk", "list-phone", "document-phone"])
def test_the_box_being_typed_in_is_never_replaced(tmp_path, monkeypatch, place, width, card):
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, _base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        b = computer()
        if place == "list":
            box = _box(b, card)
        else:
            b.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
            item = b.frame_locator("#content-frame").locator(f'[data-strip-item="{card}"]')
            if item.locator('[data-decision-action="unfold"]').count():
                item.locator('[data-decision-action="unfold"]').first.click()
            box = item.locator(f'[data-decision-say-ta="{card}"]')
        box.click()
        box.evaluate("ta => { ta.dataset.same = '1'; }")
        _send(a, width, sends, 1)
        _polls(b, 1)
        assert not b.evaluate("() => window.AnnotateDocs.findComment('question-1').decision.round_pending")
        _shows(b, "0")
        assert _count(b) == "0"
        b.keyboard.type("abc first, ", delay=20)  # as shortcuts, these keys would move to other cards
        _polls(b, 1)
        b.keyboard.type("then more", delay=20)
        assert box.input_value() == "abc first, then more"
        assert box.get_attribute("data-same") == "1"
        # The card itself follows once the cursor has left it.
        b.evaluate("""() => { for (const d of [document, document.getElementById('content-frame').contentDocument]) d.activeElement && d.activeElement.blur(); }""")
        _polls(b, 1)
        assert b.locator('#comment-list [data-comment-id="question-1"] .answer-note .send-state.is-pending').count() == 0


def test_an_answer_replaced_but_not_sent_shows_here_and_still_counts(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        a = computer()
        _add(a, "question-1", "Original")
        b = computer()
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": "Latest", "defer_push": True})
        _polls(b)
        assert b.evaluate("() => window.AnnotateDocs.findComment('question-1').decision.text") == "Latest"  # it is what goes out
        assert _count(b) == "1"


@WIDTHS
def test_a_card_that_asks_something_else_now_says_so_and_stays(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, _base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        b = computer()
        _send(a, width, sends, 1)
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        asked = next(c for cards in store["anchors"].values() for c in cards if c["id"] == "question-1")
        asked["decision_request"]["prompt"] = "Delete the alpha part for good?"
        path.write_text(json.dumps(store))
        _polls(b)
        _shows(b, "0")
        assert _count(b) == "0"
        assert b.evaluate("() => window.AnnotateDocs.findComment('question-1').decision_request.prompt") == "Ship the alpha part?"
        line = b.locator('#comment-list [data-comment-id="question-1"] [role="status"]')
        playwright.expect(line).to_contain_text("Something new on this card")
        line.locator("[data-news-refresh]").click()
        b.wait_for_function("() => window.AnnotateDocs.findComment('question-1').decision_request.prompt.includes('for good')")
        assert b.locator("[data-news-refresh]").count() == 0


def _ask(directory, card_id, prompt, answered=True):
    """The agent words the question anew under the same id."""
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    card = next(c for cards in store["anchors"].values() for c in cards if c["id"] == card_id)
    card["decision_request"]["prompt"] = prompt
    if not answered:
        for key in ("decision", "decision_history", "flagged_at", "flagged_for_session", "delivery_id"):
            card.pop(key, None)
        card["status"] = "open"
    path.write_text(json.dumps(store))


def test_the_line_above_the_words_belongs_to_the_very_question_that_was_answered(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, _base, sends):
        b = computer()
        box = _box(b, "question-2")
        box.click()
        b.keyboard.type("My own words", delay=10)
        b.wait_for_timeout(500)
        line = b.locator("#comment-list [data-answered-elsewhere]")
        # What was answered is another question than the one on this screen.
        _ask(directory, "question-2", "Delete the bravo part for good?")
        a = computer()
        _add(a, "question-2", "Yes, for good")
        _send(a, 1440, sends, 1)
        _polls(b)
        assert b.evaluate("() => window.AnnotateDocs.findComment('question-2').decision_request.prompt") == "Ship the bravo part?"
        assert box.input_value() == "My own words" and line.count() == 0
        # And a question asked anew after the answer is open: the words are its answer again.
        box = _box(b, "question-3")
        box.click()
        b.keyboard.type("Words on three", delay=10)
        b.wait_for_timeout(500)
        _add(a, "question-3", "Fine")
        _send(a, 1440, sends, 2)
        _polls(b)
        playwright.expect(line).to_have_count(1)
        _ask(directory, "question-3", "Ship the charlie part twice?", answered=False)
        b.evaluate("() => window.AnnotateDocs.reload()")
        b.wait_for_function("() => window.AnnotateDocs.findComment('question-3').decision_request.prompt.includes('twice')")
        assert _box(b, "question-3").input_value() == "Words on three" and line.count() == 0
        playwright.expect(b.locator('#comment-list [data-say-hint="question-3"]')).to_contain_text("it counts as your answer")


def test_an_answer_discarded_elsewhere_never_waits_for_the_agent(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        asked = next(c for cards in store["anchors"].values() for c in cards if c["id"] == "question-1")
        asked["decision_request"]["options"] = [{"id": "accept", "label": "Yes"}, {"id": "reject", "label": "No"}]
        path.write_text(json.dumps(store))
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "accept", "text": "", "defer_push": True})
        b = computer()
        assert _count(b) == "1"
        _reviewer(base, "api/rounds/discard", {})
        b.evaluate("() => window.AnnotateDocs.reload()")
        b.wait_for_function("() => window.AnnotateDocs.findComment('question-1').decision.discarded")
        _box(b, "question-1")
        for card in (b.locator('#comment-list [data-comment-id="question-1"]'),
                     b.frame_locator("#content-frame").locator('[data-strip-item="question-1"]')):
            playwright.expect(card.locator('[data-decision-action="accept"]')).to_be_attached()  # open again
            playwright.expect(card).not_to_contain_text("Waiting for the agent")


@WIDTHS
def test_a_withdrawn_question_is_not_open_here_any_more(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, base, sends):
        b = computer()
        box = _box(b, "question-2")
        box.click()
        b.keyboard.type("My own words", delay=10)
        for n in (1, 2):
            _agent(base, f"api/comments/question-{n}", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")
        _polls(b, 3)
        assert b.evaluate("() => window.AnnotateDocs.counts('review').needs") == N - 1  # the one with his words waits for Refresh
        assert b.locator('#comment-list [data-comment-id="question-1"]').count() == 0
        frame = b.frame_locator("#content-frame")
        assert frame.locator('[data-strip-item="question-1"]').count() == 0
        look = "() => [...document.querySelectorAll('.card')].filter(c => /alpha/.test(c.textContent)).map(c => [c.className, getComputedStyle(c).display, c.innerText])"
        here = b.frames[-1].evaluate(look)
        assert here and "Needs my review" not in here[0][2]
        # Words typed on one stay, in their box, and the question stays around them until he presses Refresh.
        b.keyboard.type(", and more", delay=10)
        _shows(b, "1")
        assert box.input_value() == "My own words, and more" and _count(b) == "1"
        b.evaluate("() => document.activeElement.blur()")
        _polls(b, 1)
        card = b.locator('#comment-list [data-comment-id="question-2"]')
        assert box.input_value() == "My own words, and more" and card.locator('[data-decision-action="custom"]').count() == 2
        assert frame.locator('textarea[data-strip-say="question-2"]').input_value() == "My own words, and more"
        b.evaluate("() => window.AnnotateDocs.reload()")
        b.wait_for_timeout(1000)
        playwright.expect(card).to_contain_text("goes as a reply when you send")
        assert card.locator("textarea").first.input_value() == "My own words, and more"
        assert card.locator('[data-decision-action="custom"]').count() == 0
        b.evaluate("() => window.AnnotateDocs.reload()")
        b.wait_for_timeout(1000)
        assert b.frames[-1].evaluate(look) == here  # a Refresh shows the same


def test_more_than_200_older_answers_come_in_turn_and_typed_text_keeps_its_place(tmp_path, monkeypatch):
    """One read names 200 older cards at most: first those with typed text, then those not read yet."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        _publish(tmp_path, directory, base, "v2")
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        left = next(c for cards in store["anchors"].values() for c in cards if c["id"] == "question-9")
        old = {**{k: left[k] for k in ("author", "created_at", "text", "decision_request")}, "version": "v1", "status": "open"}
        for n in range(205):
            store["anchors"][f"d:old{n}"] = [{**old, "id": f"old-{n:03}", "anchor_id": f"d:old{n}", "number": 100 + n,
                                             "decision_request": {**old["decision_request"], "prompt": f"Older question {n}?"}}]
        store["anchors"]["d:typed"] = [{**old, "id": "typed-on", "anchor_id": "d:typed", "number": 400, "status": "addressed_by_agent", "response_text": "Done."}]
        path.write_text(json.dumps(store))
        b = computer()
        b.evaluate("() => localStorage.setItem('annotate:drafts:/:review', JSON.stringify({ 'say:typed-on': 'My words' }))")
        named = []
        b.on("request", lambda r: named.append(r.url.split("also=")[1].split(",")) if "/comments.json" in r.url and "also=" in r.url else None)
        b.reload(wait_until="networkidle")
        b.wait_for_function("() => !!window.AnnotateDocs.findComment('typed-on')")
        now = "2026-12-01T10:00:00Z"
        for n in range(205):  # answered and sent from another computer: the short list leaves them out
            store["anchors"][f"d:old{n}"][0].update(decision={"verdict": "comment", "text": "Yes", "by": "reviewer@example.com", "ts": now},
                                                     flagged_for_session=True, flagged_at=now)
        path.write_text(json.dumps(store))
        _polls(b, 4)
        assert b.evaluate("() => window.AnnotateDocs.comments().filter(c => /^old-/.test(c.id) && c.decision?.text === 'Yes').length") == 205
        assert max(map(len, named)) == 200 and all("typed-on" in ids for ids in named)
        assert b.evaluate("() => document.getElementById('comment-list').innerText.includes('no longer on this page')") is False


WHERE = pytest.mark.parametrize("where", ["list", "document"])


def _place(page, where):
    box = (page.locator('#comment-list [data-decision-say-ta="question-1"]') if where == "list"
           else page.frame_locator("#content-frame").locator('textarea[data-strip-say="question-1"]'))
    if where == "list":
        return _box(page, "question-1")
    folded = page.frame_locator("#content-frame").locator('[data-strip-item="question-1"] [data-decision-action="unfold"]')
    if folded.count():
        folded.click()
    return box


def _leave(page):
    page.evaluate("() => { document.activeElement?.blur(); document.getElementById('content-frame').contentDocument.activeElement?.blur(); }")


@WHERE
@pytest.mark.parametrize("change", ["withdrawn", "answered", "discarded"])
def test_words_in_a_box_he_has_left_stay_in_that_very_box(tmp_path, monkeypatch, change, where):
    """Whatever arrives from elsewhere: the text stays where it was typed."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        if change == "discarded":
            _reviewer(base, "api/comments/question-1/decision", {"verdict": "accept", "defer_push": True})
        b = computer()
        box = _place(b, where)
        box.click()
        b.keyboard.type("My own words", delay=10)
        b.wait_for_timeout(400)
        _leave(b)
        if change == "withdrawn":
            _agent(base, "api/comments/question-1", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")
        elif change == "answered":
            _reviewer(base, "api/comments/question-1/decision", {"verdict": "accept", "defer_push": True})
            _reviewer(base, "api/rounds/submit", {})
        else:
            _reviewer(base, "api/rounds/discard", {})
        _polls(b, 3)
        playwright.expect(box).to_be_visible()
        playwright.expect(box).to_have_value("My own words")
        assert b.locator('#comment-list .decision-stranded').count() == 0


@WHERE
def test_a_withdrawn_question_waits_while_its_empty_box_is_in_use(tmp_path, monkeypatch, where):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        b = computer()
        box = _place(b, where)
        box.click()
        _agent(base, "api/comments/question-1", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")
        _polls(b, 3)
        b.keyboard.type("Begun after it", delay=10)
        b.wait_for_timeout(400)
        assert box.input_value() == "Begun after it"
        _leave(b)
        _polls(b)
        playwright.expect(box).to_have_value("Begun after it")
