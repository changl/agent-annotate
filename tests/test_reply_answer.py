"""agent-annotate-5wxh: a reply on an open question is its answer. The two are one text: what the reviewer edits or deletes
is what goes out, and the receipt says the same."""
import json
import uuid

import pytest
from test_comment_carryover import _call, server  # noqa: F401
from test_comment_carryover import _create_card as _question

ME = "reviewer@example.com"


def _card(directory):
    return json.loads((directory / "comments.json").read_text())["anchors"]["s:old"][0]


def _reply(httpd, cid, text):
    assert _call(httpd, "POST", f"/api/comments/{cid}/reply", {"text": text}, author=ME)[0] == 200


def _send(httpd, directory, cid):
    """(the answers of the round, the line its receipt has for the card)."""
    before = len(_rounds(directory))
    code, out = _call(httpd, "POST", "/api/rounds/submit", {"send_id": "send-" + uuid.uuid4().hex, "receipt": [{"cat": "review", "label": "#1", "answer": "as the tab had it", "id": cid}]}, author=ME)
    assert code == 200, out
    return ([a["text"] for a in _rounds(directory)[-1]["answers"]], [x["answer"] for x in _rounds(directory)[-1]["receipt"]]) if len(_rounds(directory)) > before else ([], [])


def _rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(x) for x in path.read_text().split("\n") if x] if path.exists() else []


@pytest.fixture
def handled(server):  # noqa: F811
    """A question the agent marked as handled without an answer; the reviewer replied."""
    httpd, directory, _ = server
    cid = _question(httpd, "addressed_by_agent")["id"]
    _reply(httpd, cid, "Old words")
    return httpd, directory, cid


def test_an_edited_reply_is_the_answer(handled):
    httpd, directory, cid = handled
    ts = _card(directory)["replies"][0]["ts"]
    assert _call(httpd, "PUT", f"/api/comments/{cid}/replies/0", {"ts": ts, "text": "New words"}, author=ME)[0] == 200
    assert _card(directory)["decision"]["text"] == "New words"
    assert _send(httpd, directory, cid) == (["New words"], ["New words"])


def test_a_deleted_reply_takes_the_answer_back(handled):
    httpd, directory, cid = handled
    ts = _card(directory)["replies"][0]["ts"]
    assert _call(httpd, "DELETE", f"/api/comments/{cid}/replies/0?ts={ts}", author=ME)[0] == 200
    card = _card(directory)
    assert not card.get("decision") and card["replies"] == [] and card["status"] == "addressed_by_agent"  # as before he replied
    assert _send(httpd, directory, cid) == ([], [])


def test_a_note_after_the_deleted_reply_is_the_answer_now(handled):
    httpd, directory, cid = handled
    _reply(httpd, cid, "A second thought")
    ts = _card(directory)["replies"][0]["ts"]
    assert _call(httpd, "DELETE", f"/api/comments/{cid}/replies/0?ts={ts}", author=ME)[0] == 200
    assert _card(directory)["decision"]["text"] == "A second thought"
    assert _send(httpd, directory, cid) == (["A second thought"], ["A second thought"])


def test_another_note_does_not_change_the_answer(handled):
    httpd, directory, cid = handled
    _reply(httpd, cid, "A note")
    ts = _card(directory)["replies"][1]["ts"]
    assert _call(httpd, "PUT", f"/api/comments/{cid}/replies/1", {"ts": ts, "text": "The note, edited"}, author=ME)[0] == 200
    assert _send(httpd, directory, cid)[0] == ["Old words\n\nThe note, edited (edited)"]


def _before(directory, change):
    """A card as an earlier release left it."""
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    change(store["anchors"]["s:old"][0])
    path.write_text(json.dumps(store))


def test_a_reply_edited_before_this_release_goes_as_it_reads(handled):
    httpd, directory, cid = handled
    _before(directory, lambda c: c["replies"][0].update(text="New words", edited_at=c["replies"][0]["ts"]))
    shown = _call(httpd, "GET", "/comments.json?view=page", author=ME)[1]["anchors"]["s:old"][0]
    assert shown["decision"]["text"] == "New words"
    assert _send(httpd, directory, cid) == (["New words"], ["New words"])


def test_an_answer_whose_reply_was_deleted_before_this_release_stays_unsent_and_readable(handled):
    httpd, directory, cid = handled
    _before(directory, lambda c: c["replies"].clear())
    shown = _call(httpd, "GET", "/comments.json?view=page", author=ME)[1]["anchors"]["s:old"][0]
    assert shown["decision"]["text"] == "Old words" and shown["decision"]["discarded_at"] and not shown["decision"].get("round_pending")
    assert _send(httpd, directory, cid) == ([], [])


def test_a_sent_answer_stays_as_it_went(handled):
    httpd, directory, cid = handled
    assert _send(httpd, directory, cid)[0] == ["Old words"]
    ts = _card(directory)["replies"][0]["ts"]
    assert _call(httpd, "PUT", f"/api/comments/{cid}/replies/0", {"ts": ts, "text": "New words"}, author=ME)[0] == 200
    assert _card(directory)["decision"]["text"] == "Old words"
    code, out = _call(httpd, "POST", "/api/push-session", {}, author=ME)
    assert code == 200 and _rounds(directory)[-1]["answers"][0]["text"] == "New words (edited)", out
