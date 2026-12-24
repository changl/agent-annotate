"""Late answers (#40100): an answer saved on the open vN page just after v(N+1) is published stays
in view, counts under Ready to send and goes once, whatever the newer version did with its question."""

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import (
    _card,
    _open_send,
    _page,
    _poll,
    _press_send,
    _publish,
    _rounds,
    _stored,
    _words,
)

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

PROMPT = "Ship the alpha part?"  # question-1
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
ANSWERS = {"choice": "Ship now", "choice-words": "Ship now\n\n" + _words(1), "words": _words(1)}

CARD = """id => { const el = document.querySelector('#comment-list [data-comment-id="' + id + '"]');
  const section = el && el.closest('[data-section]');
  return el && { section: section.dataset.section, open: !section.querySelector('.sec-body').hidden, text: el.innerText }; }"""


def _seen(page, card_id="question-1"):
    feedback(page)
    page.wait_for_timeout(300)
    return page.evaluate(CARD, card_id)


def _count(page):
    return page.locator("#send-count").text_content()


def _answer(page, how, n=1):
    card = _card(page, n)
    if how != "choice":
        card.locator(f'[data-decision-say-ta="question-{n}"]').fill(_words(n))
    card.locator('[data-note-action="add"]' if how == "words" else '[data-decision-action="custom"][data-option-id="now"]').click()
    page.wait_for_timeout(1000)  # the save and its read


def _refresh(page, width):
    if width == 390:
        page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
    page.locator("#aa-fresh").click()
    page.wait_for_function("() => document.getElementById('content-frame').getAttribute('data-version') === 'v2'")


def _reload(page):
    page.reload(wait_until="networkidle")
    ready(page)


def _late(tmp_path, monkeypatch, width, **publish):
    """The page open on v1, with v2 published and seen by a poll."""
    directory = _page(tmp_path)
    sandbox = sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory)
    return sandbox, directory, lambda page: (
        page.set_viewport_size({"width": width, "height": 960}), page.set_default_timeout(15000), feedback(page),
        _publish(tmp_path, directory, page.url.split("#")[0], "v2", **publish), _poll(page), feedback(page))


@WIDTHS
@pytest.mark.parametrize("how", ANSWERS)
def test_an_answer_to_a_withdrawn_question_stays_in_view_and_goes_by_itself(tmp_path, monkeypatch, width, how):
    sandbox, directory, publish = _late(tmp_path, monkeypatch, width, numbers=range(2, 15))
    with sandbox as (page, _, _, sends):
        publish(page)
        _answer(page, how)
        assert _stored(directory, 1)["withdrawn"]
        for step in (lambda: None, lambda: _refresh(page, width), lambda: _reload(page)):
            step()
            card = _seen(page)
            assert card and card["section"] == "ready" and card["open"], card
            assert PROMPT in card["text"] and all(line in card["text"] for line in ANSWERS[how].split("\n\n")), card
            playwright.expect(page.locator("#send-count")).to_have_text("1", timeout=5000)
            assert _count(page) == "1"
        _open_send(page, width)
        says = page.locator("#round-confirm-sub").text_content()
        assert ("1 comment." if how == "words" else "1 answer.") in says, says
        page.keyboard.press("Escape")
        assert _press_send(page, width) is None
        wait_sends(sends, 1)
        rounds = _rounds(directory)
        assert [[(a["comment_id"], a["text"]) for a in r["answers"]] for r in rounds] == [[("question-1", ANSWERS[how])]]
        playwright.expect(page.locator("#send-count")).to_have_text("0", timeout=5000)
        assert _seen(page) is None and _count(page) == "0"


def test_an_answer_to_a_withdrawn_question_can_be_changed(tmp_path, monkeypatch):
    sandbox, directory, publish = _late(tmp_path, monkeypatch, 1440, numbers=range(2, 15))
    with sandbox as (page, _, _, sends):
        publish(page)
        _answer(page, "choice")
        _refresh(page, 1440)
        feedback(page)
        card = _card(page, 1)
        card.locator('[data-action="open-card"]').click()
        card.locator('[data-decision-action="change"]').click()
        card.locator('[data-decision-action="custom"][data-option-id="later"]').click()
        page.wait_for_timeout(1000)
        playwright.expect(page.locator("#send-count")).to_have_text("1", timeout=5000)
        assert _count(page) == "1" and "Ship later" in _seen(page)["text"]
        assert _press_send(page, 1440) is None
        assert [a["text"] for r in _rounds(directory) for a in r["answers"]] == ["Ship later"]


def test_a_note_on_a_withdrawn_question_can_be_edited_and_deleted(tmp_path, monkeypatch):
    sandbox, directory, publish = _late(tmp_path, monkeypatch, 1440, numbers=range(2, 15))
    with sandbox as (page, _, _, sends):
        publish(page)
        _answer(page, "words")
        _refresh(page, 1440)
        feedback(page)
        card = _card(page, 1)
        card.locator('[data-note-action="edit"]').click()
        card.locator("[data-note-edit]").fill("Changed words")
        card.locator('[data-note-action="save"]').click()
        page.wait_for_timeout(1000)
        playwright.expect(page.locator("#send-count")).to_have_text("1", timeout=5000)
        assert "Changed words" in _seen(page)["text"] and _count(page) == "1"
        page.once("dialog", lambda d: d.accept())
        card.locator('[data-note-action="delete"]').click()
        page.wait_for_timeout(1000)
        playwright.expect(page.locator("#send-count")).to_have_text("0", timeout=5000)
        assert _seen(page) is None and _count(page) == "0"
        _reload(page)
        assert _seen(page) is None and _count(page) == "0"
