"""x2s0: Discard pending on the page: nothing of it is sent, counted or lost, and page and server judge every card alike."""

import json

import pytest
from single_page import CHROME, feedback
from test_send_small_fix import N, _reviewer, _store
from test_send_window_rows import WIDTHS, _add, _computers, _count, _open, _polls, _send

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
        assert _count(a) == "1"
        _discard(a, 1440)
        a.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
        card = a.locator('#comment-list [data-comment-id="question-1"]')
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        playwright.expect(card.locator("[data-discarded]")).to_have_text(SAID + "No, blue")
        playwright.expect(card.locator(".answer-notes")).to_contain_text("Yes, the green one")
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
        assert _alike(a, directory) == ["question-1"] and _count(a) == "1"
        playwright.expect(a.locator('#comment-list [data-comment-id="question-2"] [data-discarded]')).to_have_text(SAID + "Answer 2")
