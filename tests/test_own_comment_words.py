"""What goes out of the reviewer's own comment: its words the first time and when edited, together with the replies."""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_comment_carryover import _call, server  # noqa: F401

from agent_annotate import review_history

ME, OTHER = "reviewer@example.com", "other@example.com"


def _rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(x) for x in path.read_text().split("\n") if x] if path.exists() else []


@pytest.fixture
def page(server):  # noqa: F811
    httpd, directory, bus = server

    class Page:
        def __init__(self):
            code, card = _call(httpd, "POST", "/api/comments", {"anchor_id": "s:old", "text": "First words", "version": "v1"}, author=ME)
            assert code == 201, card
            self.id = card["id"]

        def edit(self, text, author=ME, **more):
            code, out = _call(httpd, "PUT", f"/api/comments/{self.id}", {"text": text, **more}, author=author)
            assert code == 200, out

        def went_out_before(self):
            """Sent long ago: times are whole seconds, and these tests take less than one."""
            self.on_disk(created_at="2020-01-01T00:00:00Z", flagged_at="2020-01-02T00:00:00Z")

        def change(self, **fields):
            assert _call(httpd, "PUT", f"/api/comments/{self.id}", fields, author=ME)[0] == 200

        def delete(self):
            return _call(httpd, "DELETE", f"/api/comments/{self.id}", author=ME)[0]

        def stored(self):
            store = json.loads((directory / "comments.json").read_text())
            return store, next(c for items in store["anchors"].values() for c in items if c["id"] == self.id)

        def on_disk(self, **fields):
            """The card as another release left it."""
            store, card = self.stored()
            card.update(fields)
            (directory / "comments.json").write_text(json.dumps(store))

        def reply(self, text, author=ME):
            assert _call(httpd, "POST", f"/api/comments/{self.id}/reply", {"text": text}, author=author)[0] == 200

        def agent(self, **body):
            assert _call(httpd, "PUT", f"/api/comments/{self.id}", body)[0] == 200

        def rounds(self):
            return _rounds(directory)

        def bus(self):
            return bus.read_text()

        def agent_reads(self):
            store = _call(httpd, "GET", "/comments.json")[1]
            return next(c for items in store["anchors"].values() for c in items if c["id"] == self.id)

        def press(self, route):
            assert _call(httpd, "POST", route, {}, author=ME)[0] == 200

        def send(self, route="/api/push-session", author=ME, held=()):
            """The words that went out, the same in the round and in the receipt; None: nothing went."""
            before = len(_rounds(directory))
            code, out = _call(httpd, "POST", route, {"send_id": "send-" + uuid.uuid4().hex, "held": list(held), "receipt": [
                {"cat": "review", "label": "#1", "answer": "as the tab had it", "id": self.id}]}, author=author)
            assert code == 200, out
            if len(_rounds(directory)) == before:
                return None
            last = _rounds(directory)[-1]
            (answer,), (line,) = last["answers"], last["receipt"]
            assert answer["text"] == line["answer"]
            return answer["text"]
    return Page()


@pytest.mark.parametrize("route", ["/api/push-session", "/api/rounds/submit"])
@pytest.mark.parametrize("did, said", [
    (["edit"], "Edited comment: New words"),
    (["reply"], "A reply"),
    (["edit", "reply"], "Edited comment: New words\n\nA reply"),
    (["reply", "edit"], "Edited comment: New words\n\nA reply")])
def test_an_edited_comment_goes_with_the_reply(page, did, said, route):
    assert page.send(route) == "First words"
    for what in did:
        page.edit("New words") if what == "edit" else page.reply("A reply")
    assert page.send(route) == said
    assert page.send(route) is None
    page.reply("A later reply")
    assert page.send(route) == "A later reply"


def test_a_comment_never_sent_goes_with_its_reply(page):
    page.edit("Second words")
    page.reply("A reply")
    assert page.send() == "Second words\n\nA reply"


@pytest.mark.parametrize("agent", [{"status": "addressed_by_agent", "response_text": "Done."}, {"response_text": "Seen."}])
def test_an_agents_update_does_not_swallow_an_edit(page, agent):
    page.send()
    page.edit("New words")
    page.agent(**agent)
    assert page.send() == "Edited comment: New words"


def test_an_edit_after_the_send_waits_for_the_next_one(page):
    """Also within the second of the Send."""
    page.send()
    page.edit("New words")
    assert page.send(held=[page.id]) is None
    assert page.send() == "Edited comment: New words"
    page.edit("Newest words")
    assert page.send() == "Edited comment: Newest words"


def test_a_save_that_changes_nothing_is_no_edit(page):
    page.send()
    page.edit("First words")
    page.reply("A reply")
    assert page.send() == "A reply"


def test_another_reviewer_does_not_send_an_edit(page):
    page.send()
    page.edit("New words")
    assert page.send(author=OTHER) is None
    assert page.send() == "Edited comment: New words"


ADDRESSED = {"status": "addressed_by_agent", "response_text": "Done."}


@pytest.mark.parametrize("route", ["/api/push-session", "/api/rounds/submit"])
@pytest.mark.parametrize("text", ["First words", "New words"], ids=["unchanged", "changed"])
@pytest.mark.parametrize("addressed", [False, True], ids=["open", "addressed"])
@pytest.mark.parametrize("reply", [False, True], ids=["alone", "with-reply"])
def test_a_save_from_before_this_version_goes_as_it_did(page, text, addressed, reply, route):
    """Up to 2.43.6 every Save took the sent mark off, changed or not. What 2.43.6 did with such a card stays: this test
    passes there too."""
    page.send(route)
    page.on_disk(text=text, flagged_for_session=False)
    if addressed:
        page.agent(**ADDRESSED)
    if reply:
        page.reply("A reply")
    assert page.send(route) == ("A reply" if reply else None if addressed else text)
    assert page.send(route) is None


def test_an_edit_on_top_of_such_a_save_goes(page):
    page.send()
    page.on_disk(flagged_for_session=False)
    page.edit("New words")
    page.agent(**ADDRESSED)
    assert page.send() == "Edited comment: New words"


def test_a_note_of_an_edit_that_2436_sent_counts_no_more(page):
    """Back to 2.43.6 between the edit and the Send, and forward again: it sends the words and leaves the note."""
    page.send()
    page.edit("New words")
    page.on_disk(flagged_for_session=True, flagged_at="2099-01-01T00:00:00Z")
    page.on_disk(flagged_for_session=False)  # then a Save there without a change
    page.agent(**ADDRESSED)
    assert page.send() is None


@pytest.mark.parametrize("route", ["/api/push-session", "/api/rounds/submit"])
def test_a_send_that_failed_takes_the_edit_the_next_time(page, monkeypatch, route):
    page.send(route)
    page.edit("New words")
    page.agent(**ADDRESSED)
    with monkeypatch.context() as broken:
        def full(*_args, **_kwargs):
            raise OSError("no space left")
        broken.setattr(review_history, "save_round", full)
        with pytest.raises((OSError, AssertionError)):
            page.send(route)
    assert page.stored()[1]["edited_since"]
    assert page.send(route) == "Edited comment: New words"
    assert page.send(route) is None


def test_two_sends_at_once_carry_an_edit_once(page):
    page.send()
    page.edit("New words")
    page.agent(**ADDRESSED)
    before = len(page.rounds())
    with ThreadPoolExecutor(2) as both:
        list(both.map(lambda route: page.press(route), ["/api/push-session", "/api/rounds/submit"]))
    assert [a["text"] for r in page.rounds()[before:] for a in r["answers"]] == ["Edited comment: New words"]


def test_the_note_of_an_edit_stays_on_the_card(page):
    """Not in what the agent reads, nor in the round or the bus; gone after the Send."""
    page.send()
    page.edit("New words")
    page.agent(**ADDRESSED)
    page.on_disk(delivery_id=page.stored()[1]["delivery_id"])  # read from the file again, as after a restart
    assert page.stored()[1]["edited_since"]
    assert page.agent_reads()["text"] == "First words" and "edited_since" not in json.dumps(page.agent_reads())
    assert page.send() == "Edited comment: New words"
    assert "edited_since" not in page.stored()[1] and page.agent_reads()["text"] == "New words"
    assert "edited_since" not in json.dumps(page.rounds()) + page.bus()


MOVE = {"anchor_id": "s:other", "anchor_label": "Other", "target": None,
        "reanchor": {"strategy": "manual-repin", "confidence": 1.0, "ts": "2099-01-01T00:00:00Z", "by": ME}}


@pytest.mark.parametrize("route", ["/api/push-session", "/api/rounds/submit"])
@pytest.mark.parametrize("addressed", [False, True], ids=["open", "addressed"])
@pytest.mark.parametrize("did, said", [
    (["move"], None), (["move", "move"], None), (["move", "edit"], "Edited comment: New words"), (["edit", "move"], "Edited comment: New words"),
    (["move", "reply"], "A reply"), (["reply", "move"], "A reply"), (["same", "move"], None)], ids=lambda did: "-".join(did) if isinstance(did, list) else "")
def test_a_moved_pin_does_not_send_the_words_again(page, did, said, addressed, route):
    page.send(route)
    page.went_out_before()
    if addressed:
        page.agent(**ADDRESSED)
    for what in did:
        {"move": lambda: page.change(**MOVE), "edit": lambda: page.edit("New words", status="open"),
         "same": lambda: page.edit("First words", status="open"), "reply": lambda: page.reply("A reply")}[what]()
    assert page.stored()[1]["anchor_id"] == "s:other"
    assert page.send(route) == said
    assert page.send(route) is None


def test_a_comment_moved_before_it_went_out_goes_once_from_its_new_place(page):
    page.change(**MOVE)
    assert page.send() == "First words" and page.agent_reads()["anchor_id"] == "s:other"
    assert page.send() is None


@pytest.mark.parametrize("before", [[], ["move"]], ids=["alone", "moved-first"])
@pytest.mark.parametrize("after", [[], ["move"]], ids=["", "moved-after"])
def test_a_comment_opened_again_goes(page, before, after):
    """Re-open on a comment the agent handled tells it so, as before; a move hides nothing."""
    page.send()
    page.went_out_before()
    page.agent(**ADDRESSED)
    for _ in before:
        page.change(**MOVE)
    page.change(status="open")
    for _ in after:
        page.change(**MOVE)
    assert page.send() == "First words"
    assert page.send() is None


def test_a_move_saved_before_this_version_sends_nothing(page):
    """Up to 2.43.6 a move set the edit time."""
    page.send()
    page.on_disk(reanchor=MOVE["reanchor"], edited_at="2099-01-01T00:00:01Z", edited_by=ME)
    assert page.send() is None
    page.change(status="user_confirmed")
    page.change(status="open")
    assert page.send() == "First words"


def test_a_save_without_a_change_changes_nothing(page):
    page.send()
    page.went_out_before()
    page.agent(**ADDRESSED)
    before = page.stored()[1]
    page.edit("First words", status="open")
    assert page.stored()[1] == before and page.send() is None


def test_a_comment_that_went_out_is_never_deleted(page):
    """Edited or opened again it waits for a Send, but the agent has it."""
    page.send()
    page.edit("New words")
    assert page.delete() == 409


@pytest.mark.parametrize("edited_at, seen, goes", [
    ("2020-01-03T00:00:00Z", "open", False), ("2020-01-03T00:00:01Z", "open", False), ("2020-01-03T00:05:00Z", "open", True),
    ("2020-01-03T00:00:00Z", "addressed_by_agent", True), ("2020-01-03T00:00:00Z", "resolved_in_version", True)],
    ids=["move", "saved-a-second-later", "opened-again-later", "handled-then-opened-again-and-moved", "resolved-then-opened-again-and-moved"])
def test_a_re_open_from_before_this_version_goes_whatever_was_moved(page, edited_at, seen, goes):
    """Review 27. A move hides only the edit time it wrote itself, and nothing on a comment that was opened again."""
    page.send()
    page.went_out_before()
    page.on_disk(reanchor={**MOVE["reanchor"], "ts": "2020-01-03T00:00:00.400Z"}, edited_at=edited_at, edited_by=ME,
                 agent_snapshot={**page.agent_reads(), "status": seen})
    assert page.send() == ("First words" if goes else None)
    assert page.send() is None


@pytest.mark.parametrize("handled, goes", [
    ({"response_text": "Done."}, True), ({"resolved_at": "2020-01-02T12:00:00Z"}, True), ({"resolved_at": "2020-01-01T12:00:00Z"}, False),
    ({"resolved_at": "2020-01-02T12:00:00Z", "status": "resolved_in_version"}, False), ({}, False)],
    ids=["addressed", "resolved", "resolved-before-it-went-out-again", "resolved-and-not-opened-again", "never-handled"])
def test_a_re_open_from_before_november_goes_whatever_was_moved(page, handled, goes):
    """Review 27. 2.28.0 kept no agent_snapshot. Re-open and move, in either order and within a second, left these fields."""
    page.send()
    page.went_out_before()
    page.on_disk(reanchor={**MOVE["reanchor"], "ts": "2020-01-03T00:00:00.400Z"}, edited_at="2020-01-03T00:00:00Z", edited_by=ME, **handled)
    assert "agent_snapshot" not in page.stored()[1]
    assert page.send() == ("First words" if goes else None)
    assert page.send() is None
