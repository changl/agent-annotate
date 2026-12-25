"""#40118: he types while the page is still opening. What lands late, the document or the older cards, draws the cards
again; the box with his words stays where it is on the screen."""

import pytest
import test_send_window_rows
from single_page import CHROME, feedback
from test_box_with_words_stays import ANSWERED, WATCH, _leave, _moves, _place
from test_page_budget import _long_history
from test_send_small_fix import Hold, _page, _reviewer

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
LEFT = pytest.mark.parametrize("left", [False, True], ids=["typing", "left with words"])


def _type(page, box, left):
    box.click()
    page.keyboard.type("My own words", delay=5)
    page.wait_for_timeout(600)
    if left:
        _leave(page)
    box.evaluate(WATCH)
    assert _moves(page) == "ok"


@LEFT
@WIDTHS
def test_a_slow_document_moves_nothing_in_the_list(tmp_path, monkeypatch, width, left):
    with test_send_window_rows._computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        page = computer().context.new_page()
        document = Hold(page, "**/content?v=*")
        page.goto(base, wait_until="commit")
        page.locator('#comment-list [data-comment-id="question-10"]').wait_for(state="attached")
        document.wait()
        feedback(page)
        box = _place(page, "list", "question-10")
        _type(page, box, left)
        document.release()
        page.wait_for_function("() => document.querySelector('#comment-list .decision-excerpt')")  # its quoted texts are in the list
        page.wait_for_timeout(1000)
        assert _moves(page) == "ok"
        assert box.input_value() == "My own words"


@LEFT
@WIDTHS
@pytest.mark.parametrize("place", ["list", "document", "window"])
def test_slow_older_cards_move_nothing(tmp_path, monkeypatch, place, width, left):
    """The first list leaves the older cards out. Opening them asks for 50, which can take a while on a slow line."""
    def page_with_older_cards(tmp):
        directory = _page(tmp)
        _long_history(directory, 60)
        return directory
    monkeypatch.setattr(test_send_window_rows, "_page", page_with_older_cards)
    with test_send_window_rows._computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        _reviewer(base, "api/comments/question-10/decision", ANSWERED)
        page = computer()
        assert page.evaluate("() => window.AnnotateDocs.store().partial")
        older = Hold(page, "**/comments.json?view=old*")
        page.evaluate("""() => { const e = document.querySelector('#comment-list [data-section-toggle="earlier"]'); e.scrollIntoView(); e.click(); }""")
        older.wait()
        box = _place(page, place, "question-10", width)
        _type(page, box, left)
        older.release()
        page.wait_for_function("() => document.querySelectorAll('#sec-body-earlier .earlier-block').length")
        page.wait_for_timeout(1000)
        assert _moves(page) == "ok"
        assert box.input_value().endswith("My own words")


@WIDTHS
@pytest.mark.parametrize("card", ["question-1", "question-10"], ids=["at the top", "further down"])
def test_the_row_of_typed_texts_moves_nothing_when_it_comes(tmp_path, monkeypatch, card, width):
    """It comes above the list with the first words typed on this device. Opened by hand, it opens where it is."""
    with test_send_window_rows._computers(tmp_path, monkeypatch, width) as (computer, _directory, _base, _sends):
        page = computer()
        box = _place(page, "list", card)
        box.click()
        page.wait_for_timeout(500)
        assert not page.locator("#typed-here").is_visible()
        box.evaluate(WATCH)
        page.keyboard.type("My own words", delay=5)
        page.wait_for_timeout(1500)
        assert page.locator("#typed-here").is_visible()
        assert _moves(page, stop=True) == "ok"
        row = page.locator("#typed-here > button")
        row.scroll_into_view_if_needed()
        at = "() => Math.round(document.querySelector('#typed-here > button').getBoundingClientRect().top)"
        before = page.evaluate(at)
        row.click()
        page.wait_for_timeout(1500)
        assert page.locator("#typed-here .typed-words").is_visible() and page.evaluate(at) == before
