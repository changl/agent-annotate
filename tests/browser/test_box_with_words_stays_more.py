"""#40118: the table of test_box_with_words_stays.py for the boxes that belong to no question:
general feedback (in the list and in the Send window), a reply, and a comment being edited."""

import json
import urllib.request

import pytest
from single_page import CHROME, feedback
from test_box_with_words_stays import ANSWERED, STATES, run_table
from test_send_small_fix import N, _agent, _reviewer
from test_send_window_rows import _computers, _open, _polls

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")


def _request(base, path, body, method="POST"):
    request = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read() or b"{}")


def _mine(base, text="My first words"):
    return _request(base, "api/comments", {"anchor_id": "s:checks", "anchor_label": "Checks", "text": text, "version": "v1"})["id"]


def _submit(base):
    _reviewer(base, "api/rounds/submit", {})


def _card(page, card):
    page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
    return page.locator(f'#comment-list [data-comment-id="{card}"]')


def _general(page, _card_id):
    feedback(page)
    if not page.locator("#gf-ta").is_visible():
        page.locator("#general-feedback-toggle").click()
    return page.locator("#gf-ta")


def _general_in_window(page, _card_id):
    _open(page, page.viewport_size["width"])
    return page.locator("#sum-gf-ta")


def _reply(page, card):
    return _card(page, card).locator(f'[data-reply-for="{card}"]')


def _edit(page, card):
    item = _card(page, card)
    item.locator('[data-action="menu"]').click()
    item.locator('[data-action="edit"]').click()
    return item.locator(".edit-ta")


def _general_cells(base):
    answer = lambda n: _reviewer(base, f"api/comments/question-{n}/decision", ANSWERED)  # noqa: E731
    yield "discarded", None, lambda _: answer(N), lambda _: _reviewer(base, "api/rounds/discard", {})
    yield "sent", None, lambda _: answer(N), lambda _: _submit(base)
    yield "general feedback sent there", None, lambda _: answer(1), lambda _: (
        _request(base, "api/comments", {"anchor_id": "general:v1", "text": "Said elsewhere", "version": "v1"}), _submit(base))
    yield "withdrawn", None, lambda _: answer(2), lambda _: _agent(
        base, "api/comments/question-7", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")


def _answered_comment(base):
    """A comment of his that went out and that the agent answered: it has a reply box."""
    card = _mine(base)
    _submit(base)
    _agent(base, f"api/comments/{card}", {"status": "addressed_by_agent", "response_text": "Done."}, method="PUT")
    return card


def _reply_cells(base):
    made = lambda _: _answered_comment(base)  # noqa: E731
    yield "a reply saved there", None, made, lambda c: _request(base, f"api/comments/{c}/reply", {"text": "Said elsewhere"})
    yield "a reply sent there", None, made, lambda c: (_request(base, f"api/comments/{c}/reply", {"text": "Said elsewhere"}), _submit(base))
    yield "the agent says more", None, made, lambda c: _agent(base, f"api/comments/{c}", {"response_text": "Done, twice."}, method="PUT")
    yield "resolved there", None, made, lambda c: _request(base, f"api/comments/{c}/accept", {})
    yield "archived there", None, made, lambda c: _request(base, f"api/comments/{c}/archive", {})


def _edit_cells(base):
    made = lambda _: _mine(base)  # noqa: E731
    yield "sent", None, made, lambda c: _submit(base)
    yield "edited there", None, made, lambda c: _request(base, f"api/comments/{c}", {"text": "Other words"}, method="PUT")
    yield "answered by the agent", None, made, lambda c: _agent(
        base, f"api/comments/{c}", {"status": "addressed_by_agent", "response_text": "Done."}, method="PUT")
    yield "archived there", None, made, lambda c: _request(base, f"api/comments/{c}/archive", {})
    yield "deleted there", None, made, lambda c: _request(base, f"api/comments/{c}", {}, method="DELETE")


BOXES = {"general feedback": (_general_cells, _general), "general feedback in the window": (_general_cells, _general_in_window),
         "a reply": (_reply_cells, _reply), "a comment being edited": (_edit_cells, _edit)}


@STATES
@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("box", BOXES)
def test_the_boxes_of_no_question_stay_too(tmp_path, monkeypatch, box, width, state):
    cells, open_box = BOXES[box]
    run_table(tmp_path, monkeypatch, state, cells, open_box, width=width)


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_the_send_window_stays_on_the_screen_when_it_grows(tmp_path, monkeypatch, width):
    """Its top is held while a box in it has words. All of it still fits, and it is centred when opened anew or turned."""
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        _reviewer(base, f"api/comments/question-{N}/decision", ANSWERED)
        page = computer()
        _general_in_window(page, None).fill("My own words")
        rect = lambda: page.locator("#round-confirm").bounding_box()  # noqa: E731
        high = page.viewport_size["height"]
        centred = lambda: abs(rect()["y"] - (high - rect()["y"] - rect()["height"])) <= 2  # noqa: E731
        assert centred()
        top = rect()["y"]
        _reviewer(base, "api/rounds/discard", {})
        _polls(page, 2)
        assert abs(rect()["y"] - top) <= 1 and not centred()
        page.locator("#sum-list .sum-rest-hdr").click()  # all the questions: more than the screen holds
        assert 0 < rect()["y"] < 40 and rect()["y"] + rect()["height"] < high
        assert page.locator("#round-cancel-btn").is_visible() and page.locator("#sum-list").evaluate("e => e.scrollHeight > e.clientHeight")
        page.locator("#sum-list .sum-rest-hdr").click()
        page.locator("#round-cancel-btn").click()
        _open(page, width)
        assert centred()
        _reviewer(base, "api/comments/question-1/decision", ANSWERED)
        _polls(page, 2)
        assert not centred()
        high += 60
        page.set_viewport_size({"width": width, "height": high})
        page.wait_for_function("() => !document.getElementById('round-confirm').style.cssText")
        assert centred()
