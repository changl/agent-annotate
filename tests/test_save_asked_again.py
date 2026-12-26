"""A save whose reply never reached the page is asked again, by the page or by hand: the server has it once."""
import json
import time
from datetime import datetime, timezone

import pytest
from test_comment_carryover import _call, server  # noqa: F401
from test_typed_ids_server import ME, ONE, OTHER, page  # noqa: F401

from agent_annotate.copy_state import save_copy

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


# ── Asked again after something newer was done on another screen (review 29A) ──
B = {"verdict": "select", "option_id": "b", "text": "B"}


def _again(page, cid, over, code, *typed, **answer):  # noqa: F811
    return page.call("POST", f"/api/comments/{cid}/decision", {**A, "text": "A", "defer_push": True, "typed": list(typed or [SAVE]), "over": over, "again": True, **answer}, code=code)


@pytest.mark.parametrize("before", [False, True], ids=["open", "answered"])
def test_a_repeat_never_replaces_a_newer_answer(page, before):  # noqa: F811
    cid = page.ask()
    over = [page.answer(cid, text="First")["decision"]["id"] if before else ""]
    page.answer(cid, OTHER_SAVE, **B)  # another computer
    kept = _state(page, cid)
    said = _again(page, cid, over, 409)
    assert said["error"] == "it was answered somewhere else since" and said["card"]["decision"]["option_id"] == "b"
    assert _state(page, cid) == kept
    page.answer(cid, SAVE, **A, text="A", over=over)  # a first try is the last press
    assert page.card(cid)["decision"]["option_id"] == "a"


def test_a_repeat_goes_where_nothing_changed_and_over_this_devices_own(page):  # noqa: F811
    cid = page.ask()
    assert _again(page, cid, [""], 200)["decision"]["option_id"] == "a"
    third = {"id": "tab1-10-abc", "mark": "save"}
    assert _again(page, cid, ["", SAVE["id"]], 200, third, **B)["decision"]["option_id"] == "b"  # pressed while the first was on its way
    assert _again(page, cid, [""], 200)["decision"]["option_id"] == "b"  # the first once more: it is known


def test_a_repeat_after_a_discard_is_refused_and_a_known_one_changes_nothing(page):  # noqa: F811
    cid = page.ask()
    first = page.answer(cid, OTHER_SAVE, **B)["decision"]["id"]
    page.call("POST", "/api/rounds/discard", {})
    kept = _state(page, cid)
    assert "discarded" in _again(page, cid, [first], 409)["error"]
    assert "discarded" in _again(page, cid, [""], 409)["error"]
    _again(page, cid, [first], 200, OTHER_SAVE, **B)  # lost on the way back, then discarded
    assert _state(page, cid) == kept


def test_a_repeat_after_a_send_and_on_a_withdrawn_question(page):  # noqa: F811
    cid = page.ask()
    page.answer(cid, OTHER_SAVE, **B)
    page.call("POST", "/api/rounds/submit", {})
    _again(page, cid, [""], 409)
    gone = page.ask()
    page.call("PUT", f"/api/comments/{gone}", {"decision_request": None}, author="agent:test")
    _again(page, gone, [""], 200, verdict="comment", option_id=None, text="Words")  # his words are kept, the question stays withdrawn
    card = page.card(gone)
    assert card.get("withdrawn") and [r["text"] for r in card["replies"]] == ["Words"]


def test_a_repeat_never_goes_over_the_answer_on_a_newer_copy(page, server):  # noqa: F811
    old = page.ask()
    new = page.ask(version="v2")
    _, directory, _ = server
    store = json.loads((directory / "comments.json").read_text())
    for items in store["anchors"].values():
        for c in items:
            c["number"] = 7
            if c["id"] == new:
                c["origin_id"] = old
    (directory / "comments.json").write_text(json.dumps(store))
    page.answer(new, OTHER_SAVE, **B)
    _again(page, old, [""], 409)
    assert page.card(new)["decision"]["option_id"] == "b" and "decision" not in page.card(old)


@pytest.mark.parametrize("closed", ["resolved_in_version", "addressed_by_agent", "archived", "withdrawn", "later"])
@pytest.mark.parametrize("path", ["decision", "reply"])
def test_a_repeat_never_opens_a_card_that_was_closed_since(page, server, closed, path):  # noqa: F811
    cid, (_, directory, _) = page.ask(), server
    if closed == "later":
        page.call("POST", f"/api/comments/{cid}/answer-later", {"on": True})
    elif closed == "withdrawn":
        page.call("PUT", f"/api/comments/{cid}", {"decision_request": None}, author="agent:test")
    else:
        store = json.loads((directory / "comments.json").read_text())
        next(c for items in store["anchors"].values() for c in items)["status"] = closed
        (directory / "comments.json").write_text(json.dumps(store))
    kept, body = _state(page, cid), {**A, "text": "A", "defer_push": True, "typed": [SAVE], "over": [""]}
    said = page.call("POST", f"/api/comments/{cid}/{path}", {**body, "stood": "", "again": True}, code=409)
    assert said["finished"] and said["card"]["id"] == cid and _state(page, cid) == kept
    page.call("POST", f"/api/comments/{cid}/{path}", {**body, "stood": closed, "again": True})  # it was closed at the press already


def test_a_repeat_on_a_question_that_was_asked_again_is_taken(page, server):  # noqa: F811
    old, _ = page.ask(), page.ask(version="v2")
    _, directory, _ = server
    store = json.loads((directory / "comments.json").read_text())
    for items in store["anchors"].values():
        for c in items:
            c.update(number=7, origin_id=old, **({"status": "addressed_by_agent"} if c["id"] == old else {"created_at": "2999-01-01T00:00:00Z"}))
    (directory / "comments.json").write_text(json.dumps(store))
    page.call("POST", f"/api/comments/{old}/decision", {**A, "text": "A", "defer_push": True, "typed": [SAVE], "over": [""], "stood": "", "again": True})
    assert page.card(old)["decision"]["option_id"] == "a"


def test_a_repeated_edit_never_undoes_a_newer_one(page):  # noqa: F811
    cid = page.feedback(text="Old")["id"]
    edit = {"text": "Mine", "typed": [SAVE], "over": ["Old"]}
    page.call("PUT", f"/api/comments/{cid}", {"text": "Newer"})
    assert page.call("PUT", f"/api/comments/{cid}", {**edit, "again": True}, code=409)["card"]["text"] == "Newer"
    page.call("PUT", f"/api/comments/{cid}", edit)
    page.call("PUT", f"/api/comments/{cid}", {"text": "Newer"})
    page.call("PUT", f"/api/comments/{cid}", {**edit, "again": True})  # it had arrived
    assert page.card(cid)["text"] == "Newer"
    note = page.reply(cid, text="Old note")["replies"][0]
    at = f"/api/comments/{cid}/replies/0"
    page.call("PUT", at, {"ts": note["ts"], "text": "Newer note"})
    page.call("PUT", at, {"ts": note["ts"], "text": "My note", "typed": [SAVE], "over": ["Old note"], "again": True}, code=409)
    assert page.card(cid)["replies"][0]["text"] == "Newer note"


def test_a_repeat_never_brings_back_what_was_deleted(page):  # noqa: F811
    cid = page.feedback(SAVE)["id"]
    note = page.reply(cid, OTHER_SAVE, text="A note")["replies"][0]
    page.call("DELETE", f"/api/comments/{cid}/replies/0?ts=" + note["ts"].replace("+", "%2B"))
    assert not page.reply(cid, OTHER_SAVE, text="A note").get("replies")
    page.call("DELETE", f"/api/comments/{cid}")
    page.call("POST", "/api/comments", {"anchor_id": "general:v1", "text": "OK", "version": "v1", "typed": [SAVE], "again": True}, code=409)
    assert page.cards() == []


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
    said = json.loads(rounds[0])["receipt"]  # the page's number of this Send is how many lines these are
    assert first["receipt"] == again["receipt"] == page.call("GET", "/api/saved?id=send-0001")["sent"]["receipt"] == said and len(said) == 1
    assert page.card(cid)["replies"][-1]["sent_at"] is None
    assert page.call("POST", path, {**SEND, "send_id": "send-0002"})["comment_ids"] == [cid]


@pytest.mark.parametrize("path", ["/api/rounds/submit", "/api/push-session"])
def test_a_send_with_nothing_new_stays_that_when_it_is_asked_again(page, path):  # noqa: F811
    """Review 29A: another tab sent the answer first, the reply "nothing new" was lost, then a comment was written."""
    cid = page.ask()
    page.answer(cid, SAVE, **A, text="A")
    press = {"since": page.card(cid)["decision"]["ts"], "what": {cid: _parts(page, cid)}}
    page.call("POST", "/api/rounds/submit", {**SEND, "send_id": "send-other"})
    for named in (press, {}):  # also without the names, as from a tab of 2.43.7
        mine = {**SEND, **named, "send_id": f"send-mine-{len(named)}"}
        first = page.call("POST", path, mine)
        late = page.feedback(text=f"Later {len(named)}")["id"]
        events, again = page.events(), page.call("POST", path, mine)
        assert first["delivery"] == again["delivery"] == "noop" and again["comment_ids"] == [] and page.events() == events
        assert page.call("GET", f"/api/saved?id={mine['send_id']}")["sent"]["comment_count"] == 0
        assert late in page.call("POST", "/api/push-session", {**SEND, "send_id": f"send-next-{len(named)}"})["comment_ids"]


def test_a_send_answers_with_the_lines_it_recorded_also_those_the_page_did_not_list(page):  # noqa: F811
    listed, unlisted = page.ask(), page.ask()
    page.answer(listed, SAVE, **A, text="A")
    page.answer(unlisted, OTHER_SAVE, **A, text="A")
    got = page.call("POST", "/api/rounds/submit", {"send_id": "send-0003", "receipt": [{"cat": "review", "label": "#1", "answer": "A", "id": listed}]})
    assert sorted(got["comment_ids"]) == sorted([listed, unlisted]) and len(got["receipt"]) == 2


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


# ── What a page asks before it repeats, and what belongs to a press (review 29A) ──

def test_the_question_before_a_repeat(page):  # noqa: F811
    cid = page.ask()
    page.answer(cid, SAVE, **A, text="A")
    assert page.call("GET", "/api/saved?id=send-0001") == {"repeats": True, "sent": None}
    first = page.call("POST", "/api/rounds/submit", SEND)
    got = page.call("GET", "/api/saved?id=send-0001")["sent"]
    assert (got["delivery_id"], got["comment_ids"], got["comment_count"], got["edit_count"]) == (first["delivery_id"], [cid], 1, 0)
    assert page.call("GET", "/api/saved?id=")["sent"] is None


def _parts(page, cid):  # noqa: F811
    """The names the page gives them (shell.js: partNames)."""
    c = page.card(cid)
    d = c["decision"]
    return ["|".join(["answer", d["id"], d["by"], d["ts"], d["verdict"]]), *("|".join([r["author"], r["ts"], r.get("edited_at") or "", r["text"]]) for r in c["replies"])]


@pytest.mark.parametrize("after", ["answer", "changed", "note", "comment", "edit"])
def test_what_is_written_after_the_press_waits_for_the_next_send(page, server, after):  # noqa: F811
    _, directory, _ = server
    mine, own = page.ask(), page.feedback(text="Own words")["id"]
    page.answer(mine, SAVE, **A, text="A")
    what = {mine: _parts(page, mine), own: [f"comment|{own}|"]}
    press = {"since": page.card(mine)["decision"]["ts"], "what": what}  # the same second is after it, unless it is named
    if after == "answer":
        late = page.ask()
        page.answer(late, OTHER_SAVE, text="Later")
    elif after == "changed":
        page.answer(mine, OTHER_SAVE, **B)
        late = mine
    elif after == "note":
        page.reply(mine, OTHER_SAVE, text="One more")
        late = mine
    elif after == "comment":
        late = page.feedback(OTHER_SAVE, text="Another")["id"]
    else:
        page.call("PUT", f"/api/comments/{own}", {"text": "Own words, changed"})
        late = own
    sent = page.call("POST", "/api/rounds/submit", {**SEND, **press})
    assert late not in sent["comment_ids"] and late in sent["held_ids"]
    assert set(sent["comment_ids"]) == {mine, own} - {late}
    left = page.call("POST", "/api/rounds/submit", {**SEND, "send_id": "send-0002"})
    assert left["comment_ids"] == [late]


def test_an_answer_that_a_new_version_took_along_still_goes(page, server):  # noqa: F811
    """Saved in the second of the press; the page did not see the new version yet and named it on the old card."""
    old, new = page.ask(), page.ask(version="v2")
    page.answer(old, SAVE, **A, text="A")
    press = {"since": page.card(old)["decision"]["ts"], "what": {old: _parts(page, old)}}
    _, directory, _ = server
    store = json.loads((directory / "comments.json").read_text())
    cards = {c["id"]: c for items in store["anchors"].values() for c in items}
    cards[new].update(decision=cards[old].pop("decision"), replies=cards[old].pop("replies"))
    (directory / "comments.json").write_text(json.dumps(store))
    sent = page.call("POST", "/api/rounds/submit", {**SEND, **press})
    assert sent["comment_ids"] == [new] and not sent["held_ids"]


def test_what_was_there_before_the_press_goes_also_unnamed(page):  # noqa: F811
    cid = page.ask()
    page.answer(cid, SAVE, **A, text="A")
    assert page.call("POST", "/api/rounds/submit", {**SEND, "since": "2999-01-01T00:00:00Z", "what": {}})["comment_ids"] == [cid]


T = "2026-10-02T00:00:00Z"
ODD = [{"decision": "accept"}, {"decision": 5}, {"decision": ["accept"]}, {"decision": {"verdict": "comment", "typed": ["x"]}},
       {"replies": "hi"}, {"replies": ["hi", None]}, {"replies": {"k": 1}}, {"replies": [{}, {"author": None, "text": "x"}]}, {"replies": [{"author": ME, "typed": 5, "sent_at": T}]},
       {"reopened": "x"}, {"reopened": ["x"]}, {"reopened": [{"by": [ME]}]}, {"decision_history": [{"typed": 5}, "x"]}, {"restored_by": [ME], "restored_at": 5},
       {"edited_by": 5, "edited_at": 5}, {"created_at": "yesterday"}, {"created_at": None}, {"typed": "x"}, {"typed": 5}, {"typed": ["x", {}, {"id": ["x"], "mark": "save"}]}, {"typed": {"id": "x"}},
       {"deleted_saves": 5}, {"status": None}, {"text": ["x"]}]


@pytest.mark.parametrize("path", ["/api/rounds/submit", "/api/push-session"])
@pytest.mark.parametrize("names", [True, False], ids=["named", "old-tab"])
def test_oddly_stored_cards_never_stop_the_others(page, server, path, names):  # noqa: F811
    """One card whose decision was a word closed the connection of every Send. Agents and older releases stored such rows."""
    _, directory, _ = server
    cid = page.ask()
    page.answer(cid, SAVE, **A, text="A")
    own = page.feedback(OTHER_SAVE, text="Own words")["id"]
    store = json.loads((directory / "comments.json").read_text())
    odd = [{"id": f"odd-{who}-{n}", "anchor_id": "s:old", "text": "t", "author": author, "created_at": T, "version": "v1", "status": "open",
            "flagged_for_session": True, "flagged_at": T, **row} for n, row in enumerate(ODD) for who, author in (("agent", "agent:test"), ("own", ME))]
    store["anchors"]["s:old"] = [*odd, *store["anchors"]["s:old"]]
    store["deleted_saves"] = "x"
    (directory / "comments.json").write_text(json.dumps(store))
    # Beside them a card is read by the id of its text, and every save of the reviewer is taken, asked again or not.
    page.call("GET", "/comments.json?view=page&also=t:tab9-1-x")
    for again in ({}, {"again": True, "over": [""], "stood": ""}):
        note = {"id": f"tab3-{len(again)}-abc", "mark": "save"}
        page.call("POST", f"/api/comments/{own}/reply", {"text": f"Note {len(again)}", "typed": [note], **again})
        page.feedback({**note, "id": note["id"] + "d"}, text=f"More {len(again)}", **again)
        page.answer(page.ask(), {**note, "id": note["id"] + "e"}, text="Yes", **again)
    parts = {cid: _parts(page, cid), own: [f"comment|{own}|"]}
    press = {"since": page.card(cid)["decision"]["ts"], "what": parts} if names else {}
    sent = page.call("POST", path, {**SEND, **press})
    assert (own if "push" in path else cid) in {*sent["comment_ids"], *sent["held_ids"]}
    assert not any(i.startswith("odd") for i in sent["held_ids"])
    after = {c["id"]: c for c in page.cards()}
    assert all(after[c["id"]].get(key) == c.get(key) for c in odd for key in ("decision", "replies", "reopened", "typed"))


# Every kind a Send can take: how it is there before the press, and how it is made (again) after it.
def _library(directory):
    save_copy(directory, {"schema_version": 1, "blocks": [{"id": b, "title": b, "current": "r1", "status": "needs_you", "revisions": [
        {"id": "r1", "created_at": "2026-10-02T00:00:00+00:00", "author": {"id": "agent:builder"}, "status": "draft",
         "delta": {"ops": [{"insert": "Text\n"}]}}]} for b in ("one", "two")]})


KINDS = ["answer", "note", "comment", "edit", "opened-again", "finding", "restored", "library-edit", "library-approval"]


def _write(page, kind, n):  # noqa: F811
    """Something of the reviewer's of this kind; returns what the round shows of it."""
    block = ("one", "two")[n]
    if kind == "answer":
        return page.answer(page.ask(), text=f"Answer {n}")["id"]
    if kind in ("note", "opened-again", "finding", "restored"):
        cid = page.call("POST", "/api/comments", {"anchor_id": "s:old", "text": f"Look {n}", "version": "v1"}, author="agent:test", code=201)["id"]
        if kind == "note":
            page.reply(cid, text=f"Note {n}")
        elif kind == "opened-again":
            page.call("PUT", f"/api/comments/{cid}", {"status": "addressed_by_agent"}, author="agent:test")
            page.call("PUT", f"/api/comments/{cid}", {"status": "open"})
        elif kind == "finding":
            page.change(cid, fixed={"by": "agent:test", "ts": "2026-10-02T00:00:00Z", "note": "Done", "proof": []}, status="addressed_by_agent",
                        category="findings", finding={"title": "Gap"})
            page.call("POST", f"/api/comments/{cid}/reopen", {"text": f"Still wrong {n}"})
        else:
            page.change(cid, author=ME, created_at="2026-10-02T00:00:00Z")
            page.call("POST", f"/api/comments/{cid}/archive", {})
            page.call("POST", f"/api/comments/{cid}/restore", {})
        return cid
    if kind in ("comment", "edit"):
        cid = page.feedback(text=f"Words {n}")["id"]
        if kind == "edit":
            page.change(cid, created_at="2026-10-02T00:00:00Z")
            page.call("PUT", f"/api/comments/{cid}", {"text": f"Other words {n}"})
        return cid
    request = {"request_id": f"0000000{n}-0000-4000-8000-000000000000"}
    if kind == "library-edit":
        page.call("POST", f"/api/copy/{block}/revisions", {"delta": {"ops": [{"insert": f"New {n}\n"}]}, "base_revision": "r1", **request})
    else:
        page.call("POST", f"/api/copy/{block}/approve", {"revision_id": "r1", **request})
    return "r_" + request["request_id"]


def test_a_library_edit_goes_by_the_exact_press(page, server):  # noqa: F811
    """Saved in another tab just before the press, not read here yet: it goes. Saved after it, in the same second: it waits."""
    _library(server[1])
    before = _write(page, "library-edit", 0)
    time.sleep(0.01)
    press = {"since": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "what": {}}
    time.sleep(0.01)
    after = _write(page, "library-edit", 1)
    sent = [page.call("POST", "/api/rounds/submit", body)["edits"] for body in ({**SEND, **press}, {**SEND, "send_id": "send-0002"})]
    assert [[e["revision_id"] for e in edits] for edits in sent] == [[before], [after]]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("names", [True, False], ids=["named", "old-tab"])
def test_a_send_takes_no_kind_written_after_its_press(page, server, kind, names):  # noqa: F811
    """Review 29A: a Library approval given while the Send was on its way went out with it."""
    _, directory, _ = server
    _library(directory)

    def change(cid, **fields):
        store = json.loads((directory / "comments.json").read_text())
        next(c for items in store["anchors"].values() for c in items if c["id"] == cid).update(fields)
        (directory / "comments.json").write_text(json.dumps(store))
    page.change = change
    before = _write(page, kind, 0)
    pressed = datetime.now(timezone.utc)
    time.sleep(1.1 - pressed.microsecond / 1e6)  # the server's times are cut to the second
    press = {"since": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "what": {}} if names else {}
    after = _write(page, kind, 1)
    went = lambda r: {*r["comment_ids"], *(e["revision_id"] for e in r["edits"])}  # noqa: E731
    assert went(page.call("POST", "/api/rounds/submit", {**SEND, **press})) == ({before} if names else {before, after})
    if names:
        assert went(page.call("POST", "/api/rounds/submit", {**SEND, "send_id": "send-0002"})) == {after}
