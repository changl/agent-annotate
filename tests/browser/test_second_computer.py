"""#40118: a Send from another computer shows on this one without Refresh, by the server's own record of what went,
card by card; the box being typed in is never replaced. Two separate browsers on a small synthetic page."""

import json
import urllib.request

import pytest
from single_page import CHROME
from test_send_small_fix import N, _publish, _reviewer
from test_send_window_rows import _add, _box, _computers, _count, _polls, _send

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
            assert _count(page) == "0"
            assert page.locator('#comment-list [data-section="ready"] .citem').count() == 0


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


def test_an_answer_replaced_but_not_sent_changes_nothing_here(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, base, _sends):
        a = computer()
        _add(a, "question-1", "Original")
        b = computer()
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "comment", "text": "Latest", "defer_push": True})
        _polls(b)
        assert b.evaluate("() => window.AnnotateDocs.findComment('question-1').decision.text") == "Original"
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
        assert _count(b) == "0"
        assert b.evaluate("() => window.AnnotateDocs.findComment('question-1').decision_request.prompt") == "Ship the alpha part?"
        line = b.locator('#comment-list [data-comment-id="question-1"] [role="status"]')
        playwright.expect(line).to_contain_text("Something new on this card")
        line.locator("[data-news-refresh]").click()
        b.wait_for_function("() => window.AnnotateDocs.findComment('question-1').decision_request.prompt.includes('for good')")
        assert b.locator("[data-news-refresh]").count() == 0
