"""A save whose reply never reached the page is asked again, by the page or by hand: the server has it once."""
import json

import pytest
from test_comment_carryover import _call, server  # noqa: F401
from test_typed_ids_server import ME, ONE, OTHER, page  # noqa: F401

SAVE, OTHER_SAVE = {"id": "tab1-9-abc", "mark": "save"}, {"id": "tab2-9-abc", "mark": "save"}
A = {"verdict": "select", "option_id": "a"}


def _state(page, cid):  # noqa: F811
    return page.card(cid), page.events()


@pytest.mark.parametrize("answer", [{**A, "text": "A"}, {**A, "text": "A\n\nOnly on Monday"}, {"text": "Only on Monday"}, {"verdict": "accept", "text": None}],
                         ids=["choice", "choice-and-words", "words", "accept"])
@pytest.mark.parametrize("typed", [[], [SAVE], [ONE, SAVE]], ids=["old-page", "save", "words-and-save"])
def test_the_same_answer_again_changes_nothing(page, answer, typed):  # noqa: F811
    """25 December: one card had its choice five times, each with a note and "revised verdict"."""
    cid = page.ask()
    page.answer(cid, *typed, **answer)
    before = _state(page, cid)
    for _ in range(3):
        assert page.answer(cid, *typed, **answer)["decision"]["id"] == before[0]["decision"]["id"]
    assert _state(page, cid) == before and "decision_history" not in before[0]
    sent = page.call("POST", "/api/rounds/submit", {})
    assert sent["comment_count"] == 1


def test_an_old_page_that_opened_the_card_again_sends_the_words_once(page, server):  # noqa: F811
    """The words are still in its box: Send takes them as an answer in words, or as a note once it has read the answer."""
    _, directory, _ = server
    cid = page.ask()
    page.answer(cid, **A, text="A\n\nOnly on Monday")
    before = _state(page, cid)
    page.answer(cid, text="Only on Monday")
    page.reply(cid, text="Only on Monday")
    assert _state(page, cid) == before
    page.call("POST", "/api/rounds/submit", {})
    (answer,) = json.loads((directory / "rounds.ndjson").read_text())["answers"]
    assert answer["text"] == "A\n\nOnly on Monday" and answer["verdict"] == "select"


def test_what_is_not_the_same_answer_is_taken(page):  # noqa: F811
    cid = page.ask()
    page.answer(cid, **A, text="A\n\nOnly on Monday")
    page.answer(cid, verdict="select", option_id="b", text="B\n\nOnly on Monday")
    assert page.card(cid)["decision"]["option_id"] == "b"
    page.answer(cid, verdict="select", option_id="b", text="B")
    assert page.card(cid)["decision"]["text"] == "B"
    page.answer(cid, {"id": "tab1-1-x", "mark": "14:1"}, SAVE, text="Only on Monday")  # a page with ids: he chose to answer in words
    assert page.card(cid)["decision"]["verdict"] == "comment"
    assert len(page.card(cid)["decision_history"]) == 3
    page.reply(cid, text="A note")
    assert page.card(cid)["replies"][-1]["text"] == "A note"


def test_after_a_send_or_a_discard_it_is_a_new_answer(page):  # noqa: F811
    cid = page.ask()
    page.answer(cid, text="Yes")
    page.call("POST", "/api/rounds/submit", {})
    page.answer(cid, text="Yes")
    assert page.card(cid)["decision"]["round_pending"] and len(page.card(cid)["decision_history"]) == 1
    page.call("POST", "/api/rounds/discard", {})
    page.answer(cid, text="Yes")
    assert page.card(cid)["decision"]["round_pending"]


def test_a_save_that_comes_late_a_second_time_adds_nothing(page):  # noqa: F811
    """Its own id, also when a newer answer has replaced it, it was sent or it was discarded."""
    cid = page.ask()
    page.answer(cid, SAVE, **A, text="A")
    page.answer(cid, OTHER_SAVE, verdict="select", option_id="b", text="B")
    page.answer(cid, SAVE, **A, text="A")
    assert page.card(cid)["decision"]["option_id"] == "b"
    page.call("POST", "/api/rounds/submit", {})
    page.answer(cid, OTHER_SAVE, verdict="select", option_id="b", text="B")
    assert not page.card(cid)["decision"].get("round_pending")


def test_the_words_of_one_text_are_there_once_from_two_tabs(page):  # noqa: F811
    cid = page.ask()
    page.answer(cid, ONE, SAVE, text="OK")
    page.reply(cid, ONE, OTHER_SAVE)
    page.answer(cid, ONE, OTHER_SAVE, text="OK")
    card = page.card(cid)
    assert len(card["replies"]) == 1 and card["decision"]["typed"] == [ONE, SAVE]


def test_a_comment_and_a_note_are_there_once(page):  # noqa: F811
    first = page.feedback(SAVE)
    assert page.feedback(SAVE)["id"] == first["id"]
    page.reply(first["id"], OTHER_SAVE)
    page.reply(first["id"], OTHER_SAVE)
    assert len(page.cards()) == 1 and len(page.card(first["id"])["replies"]) == 1


SEND = {"send_id": "send-0001", "receipt": [{"cat": "review", "label": "#1", "answer": "A"}]}


@pytest.mark.parametrize("path", ["/api/rounds/submit", "/api/push-session"])
def test_a_send_asked_again_goes_once(page, server, path):  # noqa: F811
    """No answer arrived: the page asks under the same id. What was written meanwhile waits for the next Send."""
    _, directory, _ = server
    push = path.endswith("session")
    cid = page.feedback(SAVE)["id"] if push else page.ask()
    if not push:
        page.answer(cid, SAVE, **A, text="A")
    first = page.call("POST", path, SEND)
    page.reply(cid, OTHER_SAVE, text="And one thing more")
    events = page.events()
    again = page.call("POST", path, SEND)
    for key in ("delivery", "delivery_id", "comment_ids", "held_ids", *(["flagged_count"] if push else ["comment_count", "edit_count"])):
        assert again[key] == first[key], key
    rounds = (directory / "rounds.ndjson").read_text().splitlines()
    assert len(rounds) == 1 and page.events() == events
    assert page.card(cid)["replies"][-1]["sent_at"] is None
    assert page.call("POST", path, {**SEND, "send_id": "send-0002"})["comment_ids"] == [cid]


def test_a_push_under_the_id_of_its_round_still_goes(page):  # noqa: F811
    """Pages of older releases send both under one id."""
    cid = page.ask()
    page.answer(cid, SAVE, **A, text="A")
    page.call("POST", "/api/rounds/submit", SEND)
    note = page.feedback(OTHER_SAVE)["id"]
    assert page.call("POST", "/api/push-session", SEND)["comment_ids"] == [note]


def test_another_reviewer_answers_for_himself(page):  # noqa: F811
    cid = page.ask()
    page.answer(cid, SAVE, text="Yes")
    page.call("POST", f"/api/comments/{cid}/decision", {"verdict": "comment", "text": "Yes", "defer_push": True}, author=OTHER, code=403)
    assert page.card(cid)["decision"]["by"] == ME
