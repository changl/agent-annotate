"""What goes out of the reviewer's own comment: its words the first time and when edited, together with the replies."""
import json

import pytest
from test_comment_carryover import _call, server  # noqa: F401

ME, OTHER = "reviewer@example.com", "other@example.com"


def _rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(x) for x in path.read_text().split("\n") if x] if path.exists() else []


@pytest.fixture
def page(server):  # noqa: F811
    httpd, directory, _ = server

    class Page:
        def __init__(self):
            code, card = _call(httpd, "POST", "/api/comments", {"anchor_id": "s:old", "text": "First words", "version": "v1"}, author=ME)
            assert code == 201, card
            self.id = card["id"]

        def edit(self, text, author=ME, **more):
            code, out = _call(httpd, "PUT", f"/api/comments/{self.id}", {"text": text, **more}, author=author)
            assert code == 200, out

        def reply(self, text, author=ME):
            assert _call(httpd, "POST", f"/api/comments/{self.id}/reply", {"text": text}, author=author)[0] == 200

        def agent(self, **body):
            assert _call(httpd, "PUT", f"/api/comments/{self.id}", body)[0] == 200

        def send(self, route="/api/push-session", author=ME, held=()):
            """The words that went out, the same in the round and in the receipt; None: nothing went."""
            before = len(_rounds(directory))
            code, out = _call(httpd, "POST", route, {"send_id": "send-0001", "held": list(held), "receipt": [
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
