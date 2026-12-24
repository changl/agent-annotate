"""What goes out with Send is what stands on the card and in the Send window, and the receipt says the same."""

import pytest
import test_send_window_rows as rows
from single_page import CHROME
from test_send_small_fix import _agent, _rounds, _store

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
