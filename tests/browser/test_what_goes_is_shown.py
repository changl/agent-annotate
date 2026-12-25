"""What goes out with Send is what stands on the card and in the Send window, and the receipt says the same."""

import json
import urllib.request
import uuid
from urllib.parse import quote

import pytest
import test_send_window_rows as rows
from single_page import CHROME
from test_box_with_words_stays import WATCH, _moves
from test_send_small_fix import _agent, _reviewer, _rounds, _store

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])


def _row(page, card):
    return page.locator(f'#sum-list [data-sum-id="{card}"]').inner_text()


def _press(page):
    """Send; returns {card: its words} and the receipt's lines."""
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !AA.send.isOpen()", timeout=30000)
    page.wait_for_timeout(1000)


def _went(directory):
    last = _rounds(directory)[-1]
    return {a["comment_id"]: a["text"] for a in last["answers"]}, [x["answer"] for x in last["receipt"]]


@WIDTHS
@pytest.mark.parametrize("how", ["edited", "deleted"])
def test_a_reply_that_is_the_answer_is_one_text(tmp_path, monkeypatch, width, how):
    """agent-annotate-5wxh: the agent marked a question as handled; the reviewer's reply on it is its answer."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _agent(base, "api/comments/question-1", {"status": "addressed_by_agent", "response_text": "Handled so."}, method="PUT")
        page = computer()
        page.on("dialog", lambda d: d.accept())
        card = page.locator('#comment-list [data-comment-id="question-1"]')

        def opened():
            page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
            if card.locator(".citem-line-txt").count():
                card.locator(".citem-line-txt").first.click()
                page.wait_for_timeout(500)
            if width == 390:  # the tap also went to its place in the document
                page.evaluate("() => AnnotateDocs.setMobileSheetOpen(true)")

        opened()
        card.locator('[data-reply-for="question-1"]').fill("Old words")
        card.locator('[data-action="reply"]').click()
        page.wait_for_function("() => (AnnotateDocs.findComment('question-1').decision || {}).via === 'reply'")
        opened()
        assert card.locator(".answer-note-txt").all_inner_texts() == ["Old words"]
        if how == "edited":
            card.locator('[data-note-action="edit"]').click()
            card.locator("[data-note-edit]").fill("New words")
            card.locator('[data-note-action="save"]').click()
            playwright.expect(card.locator(".answer-note-txt")).to_have_text(["New words"])
            rows._open(page, width)
            assert "New words" in _row(page, "question-1") and "Old words" not in _row(page, "question-1")
            _press(page)
            assert _went(directory) == ({"question-1": "New words"}, ["New words"])
        else:
            card.locator('[data-note-action="delete"]').click()
            page.wait_for_function("() => !AnnotateDocs.findComment('question-1').decision")
            playwright.expect(page.locator("#send-count")).to_have_text("0")
            assert page.locator('#comment-list', has_text="Old words").count() == 0
            assert not _rounds(directory) and not next(c for c in _store(directory) if c["id"] == "question-1").get("decision")


def _answer(base, card, text, option=None):
    _reviewer(base, f"api/comments/{card}/decision", {"verdict": "select" if option else "comment", "text": text, "option_id": option, "defer_push": True})


def _note(base, card, text):
    _reviewer(base, f"api/comments/{card}/reply", {"text": text})


def _change(base, directory, card, old, new=None):
    """A note of his edited on another computer, or deleted."""
    replies = next(c for c in _store(directory) if c["id"] == card)["replies"]
    i = next(i for i, r in enumerate(replies) if r["text"] == old)
    url = f"{base}api/comments/{card}/replies/{i}" + ("" if new else "?ts=" + quote(replies[i]["ts"]))
    body = json.dumps({"ts": replies[i]["ts"], "text": new}).encode() if new else None
    with urllib.request.urlopen(urllib.request.Request(url, method="PUT" if new else "DELETE", data=body, headers={"Content-Type": "application/json"}), timeout=10) as out:
        assert out.status == 200


def _sent_before(base, card):
    _answer(base, card, "Ship now", "now")
    _reviewer(base, "api/rounds/submit", {})


@WIDTHS
@pytest.mark.parametrize("window", ["open", "opened-later"])
def test_a_note_edited_elsewhere_reads_as_it_goes(tmp_path, monkeypatch, width, window):
    """agent-annotate-ffbu"""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _sent_before(base, "question-1")
        _note(base, "question-1", "Old note")
        page = computer()
        if window == "open":
            rows._open(page, width)
        _change(base, directory, "question-1", "Old note", "New note")
        rows._polls(page)
        if window != "open":
            rows._open(page, width)
        assert "New note" in _row(page, "question-1") and "Old note" not in _row(page, "question-1")
        rows._shows(page, "1", "#sum-send-n")
        _press(page)
        assert _went(directory) == ({"question-1": "New note (edited)"}, ["New note (edited)"])


@WIDTHS
def test_a_card_listed_for_its_note_shows_the_answer_given_elsewhere(tmp_path, monkeypatch, width):
    """agent-annotate-f53p, the Review part"""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _sent_before(base, "question-1")
        _note(base, "question-1", "The note")
        page = computer()
        rows._open(page, width)
        _answer(base, "question-1", "Ship later", "later")
        rows._polls(page)
        row = _row(page, "question-1")
        assert "Ship later" in row and "The note" in row
        assert "1 answer" in page.locator("#round-confirm-sub").inner_text()
        rows._shows(page, "1", "#sum-send-n")
        _press(page)
        assert _went(directory) == ({"question-1": "Ship later\n\nThe note"}, ["Ship later\n\nThe note"])


@WIDTHS
def test_an_answer_and_its_notes_are_all_in_the_row(tmp_path, monkeypatch, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        page = computer()
        rows._add(page, "question-1", "Said here")
        rows._add(page, "question-1", "First note")
        rows._add(page, "question-1", "Second note")
        rows._open(page, width)
        assert [w for w in ("Said here", "First note", "Second note") if w not in _row(page, "question-1")] == []
        _change(base, directory, "question-1", "First note")  # deleted elsewhere, the rest still waits
        rows._polls(page)
        assert "First note" not in _row(page, "question-1") and "Second note" in _row(page, "question-1")
        _press(page)
        assert _went(directory) == ({"question-1": "Said here\n\nSecond note"}, ["Said here\n\nSecond note"])


@WIDTHS
def test_words_being_typed_stay_when_the_card_changes_elsewhere(tmp_path, monkeypatch, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _answer(base, "question-1", "Ship now", "now")
        _note(base, "question-1", "Old note")
        page = computer()
        rows._open(page, width)
        page.locator('#sum-list [data-sum-edit="question-1"]').click()
        box = page.locator('#sum-list [data-decision-say-ta="question-1"]')
        box.click()
        page.keyboard.type("Half a sen", delay=10)
        _change(base, directory, "question-1", "Old note", "New note")
        rows._polls(page)
        page.keyboard.type("tence", delay=10)
        assert box.input_value() == "Half a sentence"
        assert "New note" in _row(page, "question-1") and "Old note" not in _row(page, "question-1")


def _box_of_a_sent_answer(page, width):
    """The cursor in the empty box of question-1, which stands under "Not in this Send"."""
    rows._open(page, width)
    rest = page.locator('#sum-list .sum-rest-hdr[aria-expanded="false"]')
    if rest.count():
        rest.click()
    page.locator('#sum-list [data-sum-edit="question-1"]').click()
    box = page.locator('#sum-list [data-decision-say-ta="question-1"]')
    box.click()
    page.wait_for_timeout(600)
    return box


@WIDTHS
@pytest.mark.parametrize("then", ["leaves-the-box", "presses-send"])
def test_an_empty_box_stays_when_a_note_arrives_elsewhere(tmp_path, monkeypatch, width, then):
    """The answer went out before, so only that note brings the card into this Send."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _sent_before(base, "question-1")
        _answer(base, "question-2", "Waits")
        page = computer()
        box = _box_of_a_sent_answer(page, width)
        _note(base, "question-1", "Noted there")
        rows._polls(page)
        assert box.evaluate("b => b === document.activeElement") and "Noted there" in _row(page, "question-1")
        rows._shows(page, "2", "#sum-send-n")
        assert rows._window(page)[2] == ["question-2", "question-1"]
        if then == "leaves-the-box":
            page.locator('#sum-list [data-sum-edit="question-1"]').click()
            assert not box.count() and "Noted there" in _row(page, "question-1")
        _press(page)
        words, lines = _went(directory)
        assert words == {"question-1": "Noted there", "question-2": "Waits"} and sorted(lines) == ["Noted there", "Waits"]


@WIDTHS
@pytest.mark.parametrize("order", [(0, 1, 2, 3, 4), (1, 3, 0, 4, 2), (3, 2, 1, 0, 4)], ids=["note-first", "other-card-first", "answer-first"])
def test_an_empty_box_stays_through_a_series_of_changes_elsewhere(tmp_path, monkeypatch, width, order):
    """Review 26: the first change kept the box, the second took it away."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _sent_before(base, "question-1")
        _sent_before(base, "question-4")
        _answer(base, "question-2", "Waits")
        _note(base, "question-2", "Old note")
        page = computer()
        box = _box_of_a_sent_answer(page, width)
        box.evaluate(WATCH)
        changes = [("a note on this card", lambda: _note(base, "question-1", "Noted there")),
                   ("the waiting note of another card edited", lambda: _change(base, directory, "question-2", "Old note", "New note")),
                   ("a note on another card", lambda: _note(base, "question-4", "Another note")),
                   ("an answer on this card", lambda: _answer(base, "question-1", "Ship later", "later")),
                   ("a Send from there", lambda: _reviewer(base, "api/rounds/submit", {}))]
        for name, change in [changes[i] for i in order]:
            change()
            rows._polls(page)
            assert _moves(page) == "ok", name
            assert box.evaluate("b => b === document.activeElement") and box.input_value() == "", name
        page.keyboard.type("My own words", delay=5)
        assert box.input_value() == "My own words"
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.press("Delete")
        _note(base, "question-1", "The last note")
        rows._polls(page)
        assert box.evaluate("b => b === document.activeElement")
        _moves(page, stop=True)
        page.locator('#sum-list [data-sum-edit="question-1"]').click()  # he closes it
        left = _going(directory)
        assert "question-1" in left and set(rows._window(page)[2]) == set(left)
        rows._shows(page, str(len(left)), "#sum-send-n")
        assert not box.count() and all(text in _row(page, card) for card, texts in left.items() for text in texts)
        _press(page)
        words, lines = _went(directory)
        assert words == {card: "\n\n".join(texts) for card, texts in left.items()} and sorted(lines) == sorted(words.values())


def _going(directory):
    """{card: its unsent answer and notes}, read from what is stored."""
    out = {}
    for c in _store(directory):
        d = c.get("decision") or {}
        notes = [r["text"] + (" (edited)" if r.get("edited_at") else "") for r in c.get("replies") or [] if "sent_at" in r and not r["sent_at"]
                 and not (d.get("round_pending") and r["ts"] == d["ts"] and d["text"] in r["text"])]
        texts = ([d["text"]] if d.get("round_pending") else []) + notes
        if texts:
            out[c["id"]] = texts
    return out


SHELVES = pytest.mark.parametrize("view", ["findings", "library"])


def _tab(page, view):
    return page.locator(f'#sum-list [data-sum-tab="{view}"]').inner_text()


@WIDTHS
@SHELVES
@pytest.mark.parametrize("window", ["open", "opened-later", "sent-before-a-read"])
def test_an_answer_given_elsewhere_in_another_tab_is_shown_and_listed(tmp_path, monkeypatch, width, view, window):
    """agent-annotate-f53p: a finding, and the Library's question."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        _answer(base, "question-1", "Ship now", "now")
        page = computer()
        rows._shows(page, "1")
        if window != "opened-later":
            rows._open(page, width)
            page.wait_for_timeout(2100)  # the Send reads for itself again
        _answer(base, f"{view}-1", "Do it", "yes")
        _note(base, f"{view}-1", "But small")
        if window != "sent-before-a-read":
            rows._polls(page)
            rows._shows(page, "2")
            if window == "opened-later":
                rows._open(page, width)
            rows._shows(page, "2", "#sum-send-n")
            assert "Do it" in _tab(page, view) and "But small" in _tab(page, view)
        _press(page)
        words, lines = _went(directory)
        assert words[f"{view}-1"].endswith("Do it\n\nBut small") and sorted(lines) == ["Do it\n\nBut small", "Ship now"]
        rows._shows(page, "0")
        page.evaluate("() => { window.AA.rail.setTab('history'); window.AA.rail.setFilter('all'); }")
        playwright.expect(page.locator("#history-body")).to_contain_text("But small")


@WIDTHS
@SHELVES
def test_an_answer_changed_elsewhere_in_another_tab_reads_as_it_goes(tmp_path, monkeypatch, width, view):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        _answer(base, f"{view}-1", "Do it", "yes")
        page = computer()
        rows._open(page, width)
        assert "Do it" in _tab(page, view)
        _answer(base, f"{view}-1", "Leave it", "no")
        rows._polls(page)
        assert page.locator(f'#sum-list [data-sum-tab="{view}"] .rl-note').all_inner_texts() == ["Leave it"]
        rows._shows(page, "1", "#sum-send-n")
        _press(page)
        assert _went(directory)[1] == ["Leave it"]


@WIDTHS
@pytest.mark.parametrize("place", ["finding:1", "copy:item1", "d:q1", "general:v1"])
def test_a_comment_made_elsewhere_is_shown_and_listed(tmp_path, monkeypatch, width, place):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        page = computer()
        rows._shows(page, "0")
        kind = {"category": "findings"} if place.startswith("finding") else {}
        _reviewer(base, "api/comments", {"anchor_id": place, "text": "First line\nSecond line", "version": "v1", **kind})
        rows._polls(page)
        rows._shows(page, "1")
        rows._open(page, width)
        assert "Second line" in page.locator("#sum-list").inner_text()
        rows._shows(page, "1", "#sum-send-n")
        _press(page)
        words, lines = _went(directory)
        assert list(words.values()) == lines == ["First line\nSecond line"]
        rows._shows(page, "0")


@WIDTHS
@pytest.mark.parametrize("window", ["opened-later", "sent-before-a-read"])
def test_a_library_edit_made_elsewhere_has_its_line(tmp_path, monkeypatch, width, window):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        _answer(base, "question-1", "Ship now", "now")
        page = computer()

        def edit(n):
            _reviewer(base, f"api/copy/item{n}/proposal", {"delta": {"ops": [{"insert": "Better copy.\n"}]}, "base_revision": "r1", "request_id": str(uuid.uuid4())})
        if window == "opened-later":
            edit(1)
        rows._open(page, width)
        if window == "opened-later":
            rows._shows(page, "2", "#sum-send-n")
            assert "Item 1" in _tab(page, "library")
        else:
            edit(2)
        _press(page)
        last = _rounds(directory)[-1]
        assert [e["block_id"] for e in last["edits"]] == ["item1" if window == "opened-later" else "item2"]
        assert [(x["cat"], x["answer"]) for x in last["receipt"]] == [("review", "Ship now"), ("library", "Edited")]
