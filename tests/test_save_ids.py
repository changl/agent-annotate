"""em5q repair 2: a save the page asks for again (its answer was lost) is stored once.

The page sends one `save_id` per save, the same on every try of it. A new save of the
same words carries a new id and is kept: "yes" now and "yes" again later are two replies.
"""
from test_decision_api import _call, _card, _events, _store
from test_decision_api import server as server

R = "r@example.com"


def _q(directory):
    return _store(directory)["anchors"]["s:a"][0]


def test_an_answer_asked_again_is_stored_once_and_a_new_one_is_kept(server):
    httpd, directory, bus = server
    _, card = _call(httpd, "POST", "/api/comments", _card())
    body = {"verdict": "comment", "text": "Ship it on Friday", "defer_push": True, "save_id": "save-answer-1"}
    for _ in range(2):
        status, shown = _call(httpd, "POST", f"/api/comments/{card['id']}/decision", body, author=R)
        assert status == 200 and shown["decision"]["text"] == "Ship it on Friday"
    c = _q(directory)
    assert not c.get("decision_history") and [r["text"] for r in c["replies"]].count(c["replies"][0]["text"]) == 1
    assert len(c["replies"]) == 1
    # The same words saved again on purpose (a new id) are a revision, as before.
    _call(httpd, "POST", f"/api/comments/{card['id']}/decision", {**body, "save_id": "save-answer-2"}, author=R)
    assert len(_q(directory)["decision_history"]) == 1


def test_a_reply_asked_again_is_stored_once_and_the_same_words_later_are_kept(server):
    httpd, directory, bus = server
    _, card = _call(httpd, "POST", "/api/comments", _card())
    for _ in range(2):
        assert _call(httpd, "POST", f"/api/comments/{card['id']}/reply", {"text": "yes", "save_id": "save-reply-1"}, author=R)[0] == 200
    assert [r["text"] for r in _q(directory)["replies"]] == ["yes"]
    assert len(_events(bus, "comment_reply")) == 1
    _call(httpd, "POST", f"/api/comments/{card['id']}/reply", {"text": "yes", "save_id": "save-reply-2"}, author=R)
    assert [r["text"] for r in _q(directory)["replies"]] == ["yes", "yes"]


def test_a_new_comment_asked_again_is_made_once(server):
    httpd, directory, bus = server
    body = {"anchor_id": "s:b", "text": "Check the date", "save_id": "save-create-1"}
    first = _call(httpd, "POST", "/api/comments", body, author=R)[1]
    again = _call(httpd, "POST", "/api/comments", body, author=R)[1]
    assert again["id"] == first["id"] and len(_store(directory)["anchors"]["s:b"]) == 1
    _call(httpd, "POST", "/api/comments", {**body, "save_id": "save-create-2"}, author=R)
    assert len(_store(directory)["anchors"]["s:b"]) == 2


def test_an_edit_asked_again_is_applied_once(server):
    httpd, directory, bus = server
    created = _call(httpd, "POST", "/api/comments", {"anchor_id": "s:b", "text": "Check the date"}, author=R)[1]
    for _ in range(2):
        _call(httpd, "PUT", f"/api/comments/{created['id']}", {"text": "Check the build date", "save_id": "save-edit-1"}, author=R)
    assert _store(directory)["anchors"]["s:b"][0]["text"] == "Check the build date"
    assert len([e for e in _events(bus, "comment_updated") if e.get("comment_id") == created["id"]]) == 1


def test_the_agent_never_sees_the_pages_save_ids(server):
    httpd, directory, bus = server
    _, card = _call(httpd, "POST", "/api/comments", _card())
    _call(httpd, "POST", f"/api/comments/{card['id']}/decision",
          {"verdict": "comment", "text": "Ship it", "defer_push": True, "save_id": "save-answer-9"}, author=R)
    _call(httpd, "POST", "/api/rounds/submit", {"version": "v1"}, author=R)
    agent = _call(httpd, "GET", "/comments.json")[1]
    assert "save_ids" not in agent["anchors"]["s:a"][0]
