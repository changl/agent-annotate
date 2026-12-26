"""#40118: a draft from before 2.43.3 whose card has no box for it any more is listed under "Typed on this device",
to copy. Nothing is deleted, counted or sent, and words the server has on that card are not listed."""

import json

import pytest
from single_page import CHROME, feedback
from test_explicit_send_browser import sandbox_page
from test_old_drafts_kept import DRAFTS, _load
from test_send_small_fix import _agent, _page, _reviewer

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
LEFT = "Typed a week ago, never seen again."
SAYS = "typed earlier, not known whether it was sent"


def _rows(page):
    """[(what it says, the text, its buttons)] under "Typed on this device"."""
    row = page.locator("#typed-here > .gf-row")
    if not row.is_visible():
        return []
    if row.get_attribute("aria-expanded") == "false":
        row.click()
    page.wait_for_timeout(300)
    return page.evaluate("""() => [...document.querySelectorAll('#typed-here .typed-item')].map(i => [i.querySelector('.typed-say').textContent,
        i.querySelector('.typed-words').textContent, [...i.querySelectorAll('button')].map(b => b.textContent)])""")


def _draft(page, key):
    return json.loads(page.evaluate("k => localStorage.getItem(k)", DRAFTS)).get(key)


@WIDTHS
@pytest.mark.parametrize("why", ["archived", "note-gone", "withdrawn"])
def test_a_draft_that_no_box_shows_is_listed_to_copy(tmp_path, monkeypatch, width, why):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, _, _, _):
        base = page.url.split("#")[0]
        key = {"archived": "say:question-2", "note-gone": "note:question-2|r7", "withdrawn": "note:question-2|decision"}[why]
        if why == "archived":
            _agent(base, "api/comments/question-2/archive", {})
        elif why == "withdrawn":
            _agent(base, "api/comments/question-2", {"decision_request": None, "withdraw_reason": "Not needed"}, method="PUT")
        _load(page, base, width, {key: LEFT})
        assert _rows(page) == [["#2 · " + SAYS, LEFT, ["Copy"]]]
        assert _draft(page, key) == LEFT
        assert page.evaluate("() => window.AnnotateDocs.sendables('review').total") == 0


def test_words_the_server_has_on_that_card_are_not_listed(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, _, _, _):
        base = page.url.split("#")[0]
        _reviewer(base, "api/comments/question-2/decision", {"verdict": "comment", "text": "First this.\n\n" + LEFT, "defer_push": True})
        _agent(base, "api/comments/question-2/archive", {})
        _load(page, base, 1440, {"say:question-2": LEFT})
        assert _rows(page) == []
        assert _draft(page, "say:question-2") == LEFT  # hidden, never deleted


def test_a_draft_that_is_in_its_box_is_not_listed(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, _, _, _):
        base = page.url.split("#")[0]
        _reviewer(base, "api/comments/question-3/decision", {"verdict": "comment", "text": "Yes.", "defer_push": True})
        _load(page, base, 1440, {"say:question-1": LEFT, "say:question-3": LEFT + " Too.", "note:question-3|decision": "Yes, and more."})
        assert _rows(page) == []


@WIDTHS
def test_a_recorded_text_on_an_archived_card_is_not_called_still_in_its_box(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, _, _, _):
        base = page.url.split("#")[0]
        _load(page, base, width, {})
        page.locator('#comment-list [data-decision-say-ta="question-2"]').click()
        page.keyboard.type(LEFT, delay=2)
        _agent(base, "api/comments/question-2/archive", {})
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(1000)
        feedback(page)
        rows = _rows(page)
        assert len(rows) == 1 and rows[0][1] == LEFT and rows[0][2] == ["Show", "Copy"]
        assert rows[0][0].endswith("Not saved")
        page.locator("#typed-here .typed-item button").first.click()  # to its card, among the archived ones
        words = page.locator('#comment-list [data-comment-id="question-2"] [data-typed-lost]')
        playwright.expect(words).to_contain_text(LEFT)
        playwright.expect(words).to_be_in_viewport()
