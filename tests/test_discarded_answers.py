"""x2s0: Discard pending. The discarded answer never goes out, stays readable on its card, and only a new answer does."""

import json

import pytest
from test_decision_api import _call, _card, _events, _store
from test_decision_api import server as server

from agent_annotate.categories import comment_needs_reviewer, comment_section
from agent_annotate.submitted import comment_view
from agent_annotate.sync_server import _comment_needs_push

ME = "reviewer@example.com"
OLD = "old words"
KINDS = {"words": {"verdict": "comment", "text": OLD}, "option": {"verdict": "select", "text": OLD, "option_id": "a"},
         "option-with-words": {"verdict": "select", "text": "Ship now\n\n" + OLD, "option_id": "a"},
         "accept": {"verdict": "accept"}, "accept-with-words": {"verdict": "accept", "text": OLD},
         "changes": {"verdict": "changes", "text": OLD}, "reply": None}


def _asked(httpd):
    return _call(httpd, "POST", "/api/comments", _card())[1]["id"]


def _answer(httpd, cid, body):
    path, body = ("reply", {"text": OLD}) if body is None else ("decision", {**body, "defer_push": True})
    status, _ = _call(httpd, "POST", f"/api/comments/{cid}/{path}", body, author=ME)
    assert status in (200, 201)


def _note(httpd, cid, text):
    assert _call(httpd, "POST", f"/api/comments/{cid}/reply", {"text": text}, author=ME)[0] in (200, 201)


def _discard(httpd):
    status, result = _call(httpd, "POST", "/api/rounds/discard", {}, author=ME)
    assert status == 200
    return result["comment_ids"]


def _send(httpd, path="/api/rounds/submit"):
    return _call(httpd, "POST", path, {}, author=ME)[1]


def _stored(slug_dir):
    return next(c for cards in _store(slug_dir)["anchors"].values() for c in cards)


@pytest.fixture(params=KINDS)
def kind(request):
    return KINDS[request.param]


@pytest.mark.parametrize("path", ["/api/rounds/submit", "/api/push-session"])
def test_a_discarded_answer_does_not_go_out(server, kind, path):
    """Both routes: a tab of the version before may still count it and press Send."""
    httpd, slug_dir, bus = server
    cid = _asked(httpd)
    _answer(httpd, cid, kind)
    assert _discard(httpd) == [cid]
    card = _stored(slug_dir)
    assert not _comment_needs_push(card) and comment_needs_reviewer(card) and comment_section(card) == "needs_you"
    assert card["decision"]["discarded_at"] and (kind or {"text": OLD}).get("text") == card["decision"]["text"]
    assert _send(httpd, path)["delivery"] == "noop"
    assert not _events(bus, "round_submitted") and not _events(bus, "session_push")
    assert OLD not in json.dumps(comment_view(card))


def test_the_question_is_undecided_again(server):
    httpd, _, _ = server
    cid = _asked(httpd)
    _answer(httpd, cid, KINDS["words"])
    _discard(httpd)
    assert _call(httpd, "POST", "/api/rounds/submit", {"note": "Done"}, author=ME)[1]["undecided_ids"] == [cid]


@pytest.mark.parametrize("new", [{"verdict": "comment", "text": "new words"}, {"verdict": "select", "text": "Later", "option_id": "b"}, {"verdict": "reject"}],
                         ids=["words", "option", "reject"])
def test_a_new_answer_goes_once_without_the_old_one(server, kind, new):
    httpd, slug_dir, bus = server
    cid = _asked(httpd)
    _answer(httpd, cid, kind)
    _discard(httpd)
    _answer(httpd, cid, new)
    _send(httpd)
    answers = [a for e in _events(bus, "round_submitted") for a in e["answers"]]
    assert [(a["verdict"], a["text"]) for a in answers] == [(new["verdict"], new.get("text", ""))]
    card = _stored(slug_dir)
    view = json.dumps(comment_view(card), ensure_ascii=False)
    assert OLD not in view and "revised" not in view and "Changed to" not in view and "Accepted" not in view
    assert _send(httpd)["delivery"] == "noop"
    assert any(h.get("discarded_at") for h in card["decision_history"])  # still there for the reviewer


def test_the_very_same_answer_can_be_given_again(server, kind):
    httpd, slug_dir, bus = server
    cid = _asked(httpd)
    for _ in range(2):
        _answer(httpd, cid, kind)
        assert _stored(slug_dir)["decision"].get("round_pending") or kind is None
        if not _events(bus, "round_discarded"):
            _discard(httpd)
    _send(httpd)
    [answer] = [a for e in _events(bus, "round_submitted") for a in e["answers"]]
    assert answer["text"].count((kind or {"text": OLD}).get("text", "")) >= 1


def test_a_changed_answer_puts_the_sent_one_back_and_the_agent_sees_no_change(server, kind):
    httpd, slug_dir, bus = server
    cid = _asked(httpd)
    _answer(httpd, cid, {"verdict": "select", "text": "Sent one", "option_id": "s"})
    _send(httpd)
    seen = comment_view(_stored(slug_dir))
    _answer(httpd, cid, {"verdict": "comment", "text": "between"})  # two changes, neither sent
    if kind:
        _answer(httpd, cid, kind)
    _discard(httpd)
    card = _stored(slug_dir)
    assert card["decision"]["text"] == "Sent one" and comment_view(card) == seen and not _comment_needs_push(card)
    assert [h["text"] for h in card["decision_history"] if h.get("discarded_at")] == ["between"] + ([kind.get("text")] if kind else [])
    assert _send(httpd)["delivery"] == "noop" and len(_events(bus, "round_submitted")) == 1


def test_an_unsent_answer_he_had_replaced_does_not_go_out_either(server, kind):
    httpd, slug_dir, _ = server
    cid = _asked(httpd)
    _answer(httpd, cid, KINDS["option"])
    _answer(httpd, cid, {"verdict": "comment", "text": "second"})
    _discard(httpd)
    assert not _comment_needs_push(_stored(slug_dir)) and _send(httpd)["delivery"] == "noop"


@pytest.mark.parametrize("when", ["before the discard", "after it"])
def test_a_note_of_its_own_stays_and_goes_alone(server, kind, when):
    httpd, slug_dir, bus = server
    cid = _asked(httpd)
    _answer(httpd, cid, kind)
    if when == "before the discard":
        _note(httpd, cid, "My note")  # often in the same second as the answer
    _discard(httpd)
    if when == "after it":
        _note(httpd, cid, "My note")
    assert _comment_needs_push(_stored(slug_dir)) and comment_section(_stored(slug_dir)) in ("needs_you", "ready")
    _send(httpd)
    [answer] = [a for e in _events(bus, "round_submitted") for a in e["answers"]]
    assert answer["text"] == "My note"
    card = _stored(slug_dir)
    view = json.dumps(comment_view(card))
    assert "My note" in view and OLD not in view and not comment_view(card).get("decision")
    assert _send(httpd)["delivery"] == "noop"


def test_words_given_as_a_reply_and_then_replaced_by_an_option_stay_a_note(server):
    httpd, slug_dir, bus = server
    cid = _asked(httpd)
    _answer(httpd, cid, KINDS["reply"])
    _answer(httpd, cid, {"verdict": "select", "text": "Later", "option_id": "b"})
    _discard(httpd)
    assert _comment_needs_push(_stored(slug_dir))
    _send(httpd)
    assert [a["text"] for e in _events(bus, "round_submitted") for a in e["answers"]] == [OLD]


def _discarded_before(httpd, slug_dir, kind):
    """A card as 2.43.4 left it: `discarded` on the answer, its message waiting."""
    cid = _asked(httpd)
    _answer(httpd, cid, kind)
    _discard(httpd)
    path = slug_dir / "comments.json"
    store = json.loads(path.read_text())
    for cards in store["anchors"].values():
        for c in cards:
            for part in [c["decision"], *c["replies"]]:
                part.pop("discarded_at", None)
    path.write_text(json.dumps(store))
    return cid


def test_a_card_discarded_before_this_stays_as_it_was(server):
    httpd, slug_dir, bus = server
    _discarded_before(httpd, slug_dir, KINDS["words"])
    assert _comment_needs_push(_stored(slug_dir)) and comment_section(_stored(slug_dir)) == "ready"
    _send(httpd)
    assert [a["text"] for e in _events(bus, "round_submitted") for a in e["answers"]] == [OLD]
    assert _discard(httpd) == []  # sent: nothing left to discard


def test_pressing_discard_again_takes_a_card_discarded_before(server, kind):
    httpd, slug_dir, bus = server
    cid = _discarded_before(httpd, slug_dir, kind)
    assert _discard(httpd) == [cid]
    card = _stored(slug_dir)
    assert card["decision"]["discarded_at"] and not _comment_needs_push(card) and comment_section(card) == "needs_you"
    assert _send(httpd)["delivery"] == "noop" and not _events(bus, "round_submitted")
    assert _discard(httpd) == []


def _lines(slug_dir):
    return [line.get("answer") for line in json.loads((slug_dir / "rounds.ndjson").read_text().splitlines()[-1])["receipt"]]


@pytest.mark.parametrize("path", ["/api/rounds/submit", "/api/push-session"])
def test_history_lists_what_the_round_held_not_what_the_tab_believed(server, kind, path):
    httpd, slug_dir, _ = server
    noted, only = _asked(httpd), _call(httpd, "POST", "/api/comments", _card("s:b"))[1]["id"]
    for cid in (noted, only):
        _answer(httpd, cid, kind)
    _note(httpd, noted, "My note")
    _discard(httpd)
    line = {"cat": "review", "answer": OLD}
    sent = _call(httpd, "POST", path, {"send_id": "send-0001", "receipt": [
        {**line, "label": "#1 · Rename?", "id": noted}, {**line, "label": "#2 · Rename?", "id": only},
        {"cat": "review", "label": "General feedback", "answer": "Words", "id": "gf:review"}, {"cat": "library", "label": "Footer", "answer": "Edited"}]}, author=ME)[1]
    assert sent["comment_ids"] == [noted] and sent["gone_ids"] == [only]
    assert _lines(slug_dir) == ["My note", "Words", "Edited"]


CHOICE = {"accept": "Accepted", "reject": "Rejected", "changes": "Changes requested"}  # not in the answer's own words


@pytest.mark.parametrize("changed", [False, True], ids=["first answer", "changed answer"])
@pytest.mark.parametrize("notes", [(), ("before",), ("after",), ("before", "after")], ids=lambda n: "+".join(n) or "no note")
@pytest.mark.parametrize("answer", [*KINDS, "reject", "reject-with-words"])
def test_history_has_the_choice_and_every_note_the_round_held(server, answer, notes, changed):
    """Review 17: whatever the tab says, the line is the round's own choice and notes, in their exact words."""
    httpd, slug_dir, _ = server
    body = {**KINDS, "reject": {"verdict": "reject"}, "reject-with-words": {"verdict": "reject", "text": OLD}}[answer]
    cid = _asked(httpd)
    if changed:
        _answer(httpd, cid, {"verdict": "select", "text": "Sent one", "option_id": "s"})
        _send(httpd)
        if body is None:
            body = KINDS["words"]  # a reply on an answered card is a note
    _answer(httpd, cid, body)
    for when in notes:
        _note(httpd, cid, f"Comment: a note {when}")
    path = slug_dir / "comments.json"
    store = json.loads(path.read_text())
    [card] = [c for cards in store["anchors"].values() for c in cards]
    if "before" in notes:  # its place in the list: before the answer's own message
        card["replies"].sort(key=lambda r: r["text"] != "Comment: a note before")
        path.write_text(json.dumps(store))
    sent = _call(httpd, "POST", "/api/rounds/submit", {"send_id": "send-0001", "receipt": [
        {"cat": "review", "label": "#1 · Rename?", "answer": "What the tab believed", "id": cid}]}, author=ME)[1]
    [held] = json.loads((slug_dir / "rounds.ndjson").read_text().splitlines()[-1])["answers"]
    choice = ": ".join(x for x in (CHOICE.get(held["verdict"]), (body or {"text": OLD}).get("text")) if x)
    assert held["verdict"] == (body or {"verdict": "comment"})["verdict"] and held.get("notes", []) == [f"Comment: a note {when}" for when in notes]
    assert sent["gone_ids"] == [] and _lines(slug_dir) == ["\n\n".join([choice, *held.get("notes", [])])]


@pytest.mark.parametrize("change", [k for k in KINDS if KINDS[k]])  # a reply on an answered card is a note, no change
def test_a_discard_moves_no_reply_and_the_agents_word_stays_the_last_one(server, change):
    """An open note editor saves by its place in the list."""
    httpd, slug_dir, _ = server
    cid = _asked(httpd)
    _answer(httpd, cid, {"verdict": "select", "text": "Sent one", "option_id": "s"})
    _send(httpd)
    _call(httpd, "POST", f"/api/comments/{cid}/reply", {"text": "Which colour?", "author": "agent:test"}, author="agent:test")
    asked = comment_section(_stored(slug_dir))
    _answer(httpd, cid, {"verdict": "comment", "text": "between"})
    _answer(httpd, cid, KINDS[change])
    before = [r["text"] for r in _stored(slug_dir)["replies"]]
    _discard(httpd)
    card = _stored(slug_dir)
    assert [r["text"] for r in card["replies"]] == before and len(before) == 4
    assert [bool(r.get("discarded_at")) for r in card["replies"]] == [False, False, True, True]
    assert comment_section(card) == asked == "needs_you" and not _comment_needs_push(card)


def test_a_note_that_begins_like_a_generated_message_is_not_taken_for_it(server):
    httpd, slug_dir, bus = server
    cid = _asked(httpd)
    _answer(httpd, cid, {"verdict": "accept"})
    _note(httpd, cid, "✓ Accepted by legal too")
    _answer(httpd, cid, {"verdict": "reject"})
    path = slug_dir / "comments.json"
    store = json.loads(path.read_text())
    [card] = [c for cards in store["anchors"].values() for c in cards]
    for part in [card["decision"], *card["decision_history"], *card["replies"]]:
        part["ts"] = "2026-12-24T09:00:00Z"  # all in one second
    path.write_text(json.dumps(store))
    _discard(httpd)
    assert [r["text"] for r in _stored(slug_dir)["replies"] if not r.get("discarded_at")] == ["✓ Accepted by legal too"]
    _send(httpd)
    assert [a["text"] for e in _events(bus, "round_submitted") for a in e["answers"]] == ["✓ Accepted by legal too"]
