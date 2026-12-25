"""The ids of typed texts on the server: stored with the very text, a second try adds nothing, agents never see them."""
import json

import pytest
from test_comment_carryover import _call, server  # noqa: F401

from agent_annotate.submitted import comment_view

ME, OTHER = "reviewer@example.com", "other@example.com"
ONE, TWO, THREE = ({"id": f"tab1-{n}-abc", "mark": f"{n}:1a2b3c"} for n in (1, 2, 3))


@pytest.fixture
def page(server):  # noqa: F811
    httpd, directory, bus = server

    class Page:
        def call(self, method, path, body=None, author=ME, code=200):
            got, out = _call(httpd, method, path, body, author=author)
            assert got == code, out
            return out

        def feedback(self, *typed, text="OK", version="v1", **more):
            return self.call("POST", "/api/comments", {"anchor_id": f"general:{version}", "text": text, "version": version, "typed": list(typed), **more}, code=201)

        def ask(self, **more):
            return self.call("POST", "/api/comments", {"anchor_id": "s:old", "text": "Which?", "version": "v1", "decision_request": {
                "prompt": "Which?", "options": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]}, **more}, author="agent:test", code=201)["id"]

        def answer(self, cid, *typed, text="OK", verdict="comment", **more):
            return self.call("POST", f"/api/comments/{cid}/decision", {"verdict": verdict, "text": text, "defer_push": True, "typed": list(typed), **more})

        def reply(self, cid, *typed, text="OK", author=ME):
            return self.call("POST", f"/api/comments/{cid}/reply", {"text": text, "typed": list(typed)}, author=author)

        def cards(self):
            store = json.loads((directory / "comments.json").read_text())
            return [c for items in store["anchors"].values() for c in items]

        def card(self, cid):
            return next(c for c in self.cards() if c["id"] == cid)

        def events(self):
            return len(bus.read_text().splitlines())
    return Page()


# ── A new comment ──

def test_general_feedback_keeps_its_id_and_a_second_try_adds_nothing(page):
    first = page.feedback(ONE)
    assert first["typed"] == [ONE]
    before = page.events()
    assert page.feedback(ONE)["id"] == first["id"]
    assert page.feedback(ONE, version="v2")["id"] == first["id"]  # the tab went on to another version in between
    assert len(page.cards()) == 1 and page.events() == before


def test_the_second_try_after_a_send_adds_nothing(page):
    first = page.feedback(ONE)
    page.call("POST", "/api/push-session", {})
    assert page.feedback(ONE)["id"] == first["id"] and len(page.cards()) == 1


def test_the_same_words_with_another_id_are_another_text(page):
    assert page.feedback(ONE)["id"] != page.feedback(TWO)["id"]
    assert page.feedback()["id"] in {c["id"] for c in page.cards()} and len(page.cards()) == 2  # without an id: the unsent one again, as before


def test_a_text_typed_on_after_a_save_is_kept_beside_it(page):
    page.feedback(ONE)
    page.feedback({**ONE, "mark": "9:ffff"}, text="OK, but")
    assert [c["text"] for c in page.cards()] == ["OK", "OK, but"]


# ── A note, an answer ──

def test_two_notes_with_the_same_words_are_both_kept(page):
    cid = page.feedback(ONE, text="First")["id"]
    for typed in (TWO, TWO, THREE):
        page.reply(cid, typed)
    assert [(r["text"], r["typed"]) for r in page.card(cid)["replies"]] == [("OK", [TWO]), ("OK", [THREE])]


def test_a_reply_that_answers_the_question_keeps_the_id_once(page):
    cid = page.ask()
    page.reply(cid, ONE)
    page.reply(cid, ONE)
    card = page.card(cid)
    assert card["decision"]["via"] == "reply" and [r.get("typed") for r in card["replies"]] == [[ONE]]


def test_a_second_try_of_an_answer_adds_nothing(page):
    cid = page.ask()
    page.answer(cid, ONE)
    before, events = page.card(cid), page.events()
    assert before["decision"]["typed"] == [ONE]
    page.answer(cid, ONE)
    page.reply(cid, ONE)  # the page took the answered question for a note's place
    assert page.card(cid) == before and page.events() == events


def test_another_choice_with_the_same_note_is_another_answer(page):
    cid = page.ask()
    page.answer(cid, ONE, verdict="select", option_id="a", text="A\n\nOK")
    page.answer(cid, ONE, verdict="select", option_id="b", text="B\n\nOK")
    assert page.card(cid)["decision"]["option_id"] == "b"
    page.answer(cid, ONE, verdict="select", option_id="a", text="A\n\nOK")  # a late second try of the first
    assert page.card(cid)["decision"]["option_id"] == "b"


def test_a_late_second_try_does_not_undo_a_discard(page):
    cid = page.ask()
    page.answer(cid, ONE)
    page.call("POST", "/api/rounds/discard", {})
    page.answer(cid, ONE)
    page.reply(cid, ONE)
    card = page.card(cid)
    assert card["decision"]["discarded_at"] and card["decision"]["typed"] == [ONE] and not card["decision"].get("round_pending")
    assert page.call("POST", "/api/rounds/submit", {})["delivery"] == "noop"


def test_words_on_a_withdrawn_question_keep_their_id(page):
    cid = page.ask()
    page.call("PUT", f"/api/comments/{cid}", {"decision_request": None, "withdraw_reason": "Settled"}, author="agent:test")
    for _ in range(2):
        page.answer(cid, ONE)
    assert [r["typed"] for r in page.card(cid)["replies"] if r["author"] == ME] == [[ONE]]


# ── An edit ──

def test_an_edited_note_and_an_edited_comment_have_both_ids(page):
    cid = page.feedback(ONE, text="First")["id"]
    page.reply(cid, TWO)
    ts = page.card(cid)["replies"][0]["ts"]
    for _ in range(2):
        page.call("PUT", f"/api/comments/{cid}/replies/0", {"ts": ts, "text": "OK, new", "typed": [THREE]})
        page.call("PUT", f"/api/comments/{cid}", {"text": "Second", "typed": [THREE]})
    card = page.card(cid)
    assert card["typed"] == [ONE, THREE] and card["replies"][0]["typed"] == [TWO, THREE]


def test_a_late_second_try_does_not_undo_a_newer_edit(page):
    cid = page.feedback(ONE, text="First")["id"]
    page.reply(cid, {"id": "tab1-4-abc", "mark": "4:1"})
    ts = page.card(cid)["replies"][0]["ts"]
    for text, typed in (("Second", TWO), ("Third", THREE), ("Second", TWO)):
        page.call("PUT", f"/api/comments/{cid}/replies/0", {"ts": ts, "text": text, "typed": [typed]})
        page.call("PUT", f"/api/comments/{cid}", {"text": text, "typed": [typed]})
    card = page.card(cid)
    assert (card["text"], card["replies"][0]["text"]) == ("Third", "Third")


def test_an_edit_without_a_change_still_notes_its_id(page):
    cid = page.feedback(ONE, text="First")["id"]
    page.call("POST", "/api/push-session", {})
    before = page.card(cid)
    page.call("PUT", f"/api/comments/{cid}", {"text": "First", "typed": [TWO]})
    assert page.card(cid) == {**before, "typed": [ONE, TWO]}
    assert page.call("POST", "/api/push-session", {})["comment_ids"] == []


# ── What is refused, and who sees them ──

@pytest.mark.parametrize("typed", ["x", {"id": "a"}, [1, None, {}], [{"id": "a b", "mark": "1:a"}], [{"id": "a", "mark": "<b>"}], [{"id": "x" * 99, "mark": "1:a"}]])
def test_a_bad_id_never_costs_the_words(page, typed):
    cid = page.call("POST", "/api/comments", {"anchor_id": "general:v1", "text": "Words", "version": "v1", "typed": typed}, code=201)["id"]
    page.call("POST", f"/api/comments/{cid}/reply", {"text": "A note", "typed": typed})
    card = page.card(cid)
    assert (card["text"], card["replies"][0]["text"]) == ("Words", "A note") and "typed" not in json.dumps(card)


def test_another_reviewers_id_is_not_his(page):
    first = page.feedback(ONE)
    page.call("POST", "/api/comments", {"anchor_id": "general:v1", "text": "OK", "version": "v1", "typed": [ONE]}, author=OTHER, code=201)
    page.reply(first["id"], TWO)
    page.reply(first["id"], TWO, author=OTHER)
    assert len(page.cards()) == 2 and [r["author"] for r in page.card(first["id"])["replies"]] == [ME, OTHER]


def test_no_agent_and_no_record_of_a_send_has_them(page, server):  # noqa: F811
    _, directory, bus = server
    asked, own = page.ask(), page.feedback(ONE)["id"]
    page.answer(asked, TWO)
    page.reply(own, THREE)
    page.call("POST", "/api/rounds/submit", {})
    page.answer(asked, THREE, text="Another")  # the agent keeps its view from before
    page.reply(own, {"id": "tab1-4-abc", "mark": "4:1"})
    seen = page.call("GET", "/comments.json", author="agent:test")
    assert "OK" in json.dumps(seen) and "typed" not in json.dumps(seen)
    for shared in (False, True):
        cards = page.cards()
        before = json.dumps(cards)
        assert all("typed" not in json.dumps(comment_view(c, shared)) for c in cards)
        assert json.dumps(cards) == before
    assert "typed" not in bus.read_text() + (directory / "rounds.ndjson").read_text()


# ── The short list ──

def test_the_short_list_adds_the_card_that_holds_an_id(page, server):  # noqa: F811
    """General feedback sent from an older version is not in it, and the page does not know the card's id."""
    _, directory, _ = server
    meta = {"current": "v2", "history": [{"version": "v1"}, {"version": "v2"}]}
    (directory / "current.meta.json").write_text(json.dumps(meta))
    sent = page.feedback(ONE)["id"]
    page.call("POST", "/api/push-session", {})

    def listed(query=""):
        store = page.call("GET", "/comments.json?view=page" + query)
        return [c["id"] for items in store["anchors"].values() for c in items]
    assert sent not in listed()
    assert listed("&also=t:" + ONE["id"]).count(sent) == 1
    assert listed(f"&also={sent},t:{ONE['id']}").count(sent) == 1
    assert sent not in listed("&also=t:" + TWO["id"])
