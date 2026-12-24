"""x2s0: Discard pending on the page: nothing of it is sent, counted or lost, and page and server judge every card alike."""

import json
import time

import pytest
from single_page import CHROME, feedback
from test_explicit_send_browser import wait_sends
from test_send_small_fix import N, _reviewer, _store
from test_send_window_rows import WIDTHS, _add, _box, _computers, _count, _open, _polls, _send, _shows

from agent_annotate.sync_server import _comment_needs_push

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
SAID = "Discarded, not sent: "


def _discard(page, width):
    _open(page, width)
    page.locator("#round-discard-btn").click()
    page.wait_for_function("() => /nothing sent/.test(document.getElementById('send-note').textContent)")
    page.wait_for_timeout(800)
    feedback(page)  # the phone's panel closed for the window


def _alike(page, directory):
    """Every card the page has: would the next Send take it? The page's answer and the server's."""
    here = dict(page.evaluate("() => window.AnnotateDocs.comments().map(c => [c.id, window.AnnotateDocs.needsPush(c)])"))
    there = {c["id"]: _comment_needs_push(c) for c in _store(directory)}
    assert here and here == {i: there[i] for i in here}
    return sorted(i for i, needs in here.items() if needs)


@WIDTHS
def test_a_discarded_answer_leaves_the_send_and_stays_on_its_card(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        _reviewer(base, "api/comments/question-2/decision", {"verdict": "select", "text": "Ship later\n\nAfter the holiday", "option_id": "later", "defer_push": True})
        b = computer()
        assert _count(b) == "2"
        a.evaluate("() => window.AnnotateDocs.reload()")
        a.wait_for_timeout(800)
        _discard(a, width)
        _polls(b)
        for page in (a, b):  # the other computer follows without a Refresh
            _shows(page, "0")
            assert _count(page) == "0" and page.evaluate("() => window.AnnotateDocs.counts('review').needs") == N
            assert _alike(page, directory) == []
            for card, words in (("question-1", "Yes, the green one"), ("question-2", "Ship later — After the holiday")):
                shown = page.locator(f'#comment-list [data-section="needs"] [data-comment-id="{card}"]')
                playwright.expect(shown.locator("[data-discarded]")).to_have_text(SAID + words)
                assert shown.text_content().count(words.split(" — ")[-1]) == 1  # not a second time as a reply
                playwright.expect(page.frame_locator("#content-frame").locator(f'[data-strip-item="{card}"] [data-discarded]')).to_have_text(SAID + words)
        # Another answer goes; what was discarded does not.
        _add(a, "question-3", "After the holiday")
        _send(a, width, sends, 1)
        _add(a, "question-1", "No, the red one")
        assert a.locator('#comment-list [data-comment-id="question-1"] [data-discarded]').count() == 0
        _send(a, width, sends, 2)
        bus = [json.loads(line) for line in (tmp_path / "bus" / "sandbox" / "review.ndjson").read_text().splitlines()]
        sent = [(x["comment_id"], x["text"]) for e in bus if e["event"] == "round_submitted" for x in e["answers"]]
        assert sent == [("question-3", "After the holiday"), ("question-1", "No, the red one")]
        assert _alike(a, directory) == []


def test_a_discarded_change_shows_beside_the_answer_the_agent_has(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        _send(a, 1440, sends, 1)
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": "No, blue", "defer_push": True})
        a.evaluate("() => window.AnnotateDocs.reload()")
        a.wait_for_timeout(800)
        _shows(a, "1")
        assert _count(a) == "1"
        _discard(a, 1440)
        a.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
        card = a.locator('#comment-list [data-comment-id="question-1"]')
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        playwright.expect(card.locator("[data-discarded]")).to_have_text(SAID + "No, blue")
        playwright.expect(card.locator(".answer-notes")).to_contain_text("Yes, the green one")
        _shows(a, "0")
        assert _count(a) == "0" and _alike(a, directory) == []


def test_page_and_server_agree_on_a_note_and_on_a_card_discarded_before(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        for n in (1, 2):
            _reviewer(base, f"api/comments/question-{n}/decision", {"verdict": "comment", "text": f"Answer {n}", "defer_push": True})
        _reviewer(base, "api/rounds/discard", {})
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        cards = {c["id"]: c for items in store["anchors"].values() for c in items}
        for part in [cards["question-2"]["decision"], *cards["question-2"]["replies"]]:
            part.pop("discarded_at")  # as 2.43.4 left it: still waiting, seen and counted
        cards["question-1"]["replies"].append({"author": "reviewer@example.com", "text": "A note of its own", "ts": "2026-12-24T09:00:00Z", "sent_at": None})
        path.write_text(json.dumps(store))
        a = computer()
        assert _alike(a, directory) == ["question-1", "question-2"] and _count(a) == "2"
        _discard(a, 1440)  # nothing else is pending: the button takes the old card, not the note
        _shows(a, "1")
        assert _alike(a, directory) == ["question-1"] and _count(a) == "1"
        playwright.expect(a.locator('#comment-list [data-comment-id="question-2"] [data-discarded]')).to_have_text(SAID + "Answer 2")


NOTE = "A note of its own"


def _answer_and_note(base, directory, kind, note):
    """question-1 with an unsent answer and a separate unsent note. `changed`: an earlier answer was sent;
    `old`: discarded by 2.43.4, so its message still waits."""
    if kind == "changed":
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": "The first one", "defer_push": True})
        _reviewer(base, "api/rounds/submit", {})
    _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": "Discard me", "defer_push": True})
    if kind == "old":
        _reviewer(base, "api/rounds/discard", {})
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    card = next(c for items in store["anchors"].values() for c in items if c["id"] == "question-1")
    if kind == "old":
        for part in [card["decision"], *card["replies"]]:
            part.pop("discarded_at")
    at = 0 if note == "before" else len(card["replies"])
    card["replies"].insert(at, {"author": card["decision"]["by"], "text": NOTE, "ts": "2026-10-01T00:00:00Z" if note == "before" else card["decision"]["ts"], "sent_at": None})
    path.write_text(json.dumps(store))


def _last_round(directory):
    """(the words History lists, the words the round held)."""
    last = json.loads((directory / "rounds.ndjson").read_text().splitlines()[-1])
    return [line.get("answer") for line in last["receipt"]], [a["text"] for a in last["answers"]]


@pytest.mark.parametrize("note", ["before", "after"])
@pytest.mark.parametrize("kind", ["new", "changed", "old"])
def test_a_discard_elsewhere_arrives_beside_a_note_that_still_waits(tmp_path, monkeypatch, kind, note):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, sends):
        _answer_and_note(base, directory, kind, note)
        before = 1 if kind == "changed" else 0
        wait_sends(sends, before)
        a, b = computer(), computer()
        assert _count(a) == _count(b) == "1"
        _discard(a, 1440)
        _polls(b)
        needs = "() => window.AnnotateDocs.counts('review').needs"
        state = """() => { const c = window.AnnotateDocs.findComment('question-1'), d = window.AnnotateDocs.decisionAnswer(c);
            return [d && d.text, !!(c.decision || {}).round_pending, window.AnnotateDocs.needsPush(c), window.AnnotateDocs.items('review').map(i => i.answer)]; }"""
        assert b.evaluate(state) == a.evaluate(state) == [{"changed": "The first one"}.get(kind), False, True, [NOTE]]
        assert _count(b) == _count(a) == "1" and b.evaluate(needs) == a.evaluate(needs)
        assert _alike(b, directory) == ["question-1"]
        _send(b, 1440, sends, before + 1)
        assert _last_round(directory) == ([NOTE], [NOTE])
        _shows(b, "0")
        assert _count(b) == "0" and _alike(b, directory) == []


@pytest.mark.parametrize("cursor", ["in the box", "elsewhere"])
def test_words_typed_on_that_card_stay_when_the_discard_arrives(tmp_path, monkeypatch, cursor):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        _answer_and_note(base, directory, "new", "after")
        a, b = computer(), computer()
        _box(b, "question-1").click()
        b.keyboard.type("Still typing", delay=5)
        if cursor == "elsewhere":
            b.locator("#hdr-progress").evaluate("() => document.activeElement.blur()")
        _discard(a, 1440)
        _polls(b)
        if cursor == "in the box":
            b.keyboard.type(" here", delay=5)
        words = "Still typing here" if cursor == "in the box" else "Still typing"
        assert _box(b, "question-1").input_value() == words
        assert NOTE in b.evaluate("() => window.AnnotateDocs.findComment('question-1').replies.map(r => r.text)")
        _shows(b, "1")
        assert _count(b) == "1" and not b.evaluate("() => !!window.AnnotateDocs.findComment('question-1').decision.round_pending")


def test_history_has_what_the_round_held_when_the_tab_could_not_read(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, sends):
        _answer_and_note(base, directory, "new", "after")
        _reviewer(base, "api/comments/question-2/decision", {"verdict": "comment", "text": "Discard me too", "defer_push": True})
        a, b = computer(), computer()
        assert _count(b) == "2"
        b.route("**/comments.json*", lambda route: route.abort())  # it never hears of the discard
        _discard(a, 1440)
        _open(b, 1440)
        b.locator("#round-submit-btn").click()
        wait_sends(sends, 1)
        b.wait_for_function("() => /Nothing new/.test(document.getElementById('round-confirm-sub').textContent)", timeout=40000)
        assert _last_round(directory) == ([NOTE], [NOTE])
        assert b.locator("#round-confirm-sub").text_content() == "Nothing new to send: #2 had already gone or been discarded."
        assert "(1)" in b.locator("#send-note").text_content()


@pytest.mark.parametrize("changes", [1, 2])
@pytest.mark.parametrize("where", ["another tab", "the tab of the discard"])
def test_an_open_note_editor_saves_its_own_note_after_a_discard(tmp_path, monkeypatch, where, changes):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, sends):
        def answer(text):
            _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": text, "defer_push": True})
        answer("The first one")
        _reviewer(base, "api/rounds/submit", {})
        time.sleep(1.1)  # times are whole seconds; the discarded line shows for a change newer than the answer
        answer("Change one")
        for text in ("Note one", "Note two"):
            _reviewer(base, "api/comments/question-1/reply", {"text": text})
        if changes == 2:
            answer("Change two")
        wait_sends(sends, 1)
        a = computer()
        editing = computer() if where == "another tab" else a
        _box(editing, "question-1")
        card = editing.locator('#comment-list [data-comment-id="question-1"]')
        card.locator(".answer-note", has_text="Note one").locator('[data-note-action="edit"]').click()
        card.locator("[data-note-edit]").fill("Note one, better")
        _discard(a, 1440)
        if where == "another tab":
            _send(a, 1440, sends, 2)
            _polls(editing)
        assert card.locator("[data-note-edit]").input_value() == "Note one, better"
        card.locator('[data-note-action="save"]').click()
        playwright.expect(card.locator("[data-note-edit]")).to_have_count(0)
        stored = next(c for c in _store(directory) if c["id"] == "question-1")
        assert [r["text"] for r in stored["replies"] if r["text"].startswith("Note")] == ["Note one, better", "Note two"]
        assert "Change" not in card.locator(".answer-notes").inner_text() and card.get_by_text("Change one").count() + card.get_by_text("Change two").count() == 1


def test_the_agents_question_back_still_needs_him_after_a_discard(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": "The first one", "defer_push": True})
        _reviewer(base, "api/rounds/submit", {})
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        card = next(c for items in store["anchors"].values() for c in items if c["id"] == "question-1")
        card["replies"].append({"author": "agent:test", "text": "Which green?", "ts": card["decision"]["ts"]})
        path.write_text(json.dumps(store))
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": "No, blue", "defer_push": True})
        a = computer()
        needs = "() => window.AnnotateDocs.counts('review').needs"
        assert _count(a) == "1" and a.evaluate(needs) == N - 1
        _discard(a, 1440)
        _shows(a, "0")
        assert _count(a) == "0" and a.evaluate(needs) == N
