"""The same confirmed activity survives reissue, interruption and concurrent edits."""
import http.client
import json
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_decision_api import _events
from test_delivery import _dispatch, _sends, _target, estate  # noqa: F401
from test_version_ready import _card, _ready, _reviewer_post, _stage_round, round_server  # noqa: F401

from agent_annotate import review_history, sync_server
from agent_annotate.copy_state import load_copy, save_copy


@pytest.fixture
def page(round_server, tmp_path, monkeypatch):  # noqa: F811
    folder, httpd = round_server
    monkeypatch.setattr(httpd.RequestHandlerClass, "local_author", "reviewer@example.test")
    prior = dict(_card(), id="prior", version="v1", author="agent:test", status="open")
    prior["decision_request"]["prompt"] = prior["text"] = "Original question?"
    (folder / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [prior]}, "archived": {}}))
    meta = json.loads((folder / "current.meta.json").read_text())
    meta["owner"] = {"owner_session": "session-owner", "target": _target()}
    (folder / "current.meta.json").write_text(json.dumps(meta))
    wakes = []
    monkeypatch.setattr(sync_server.AnnotateHandler, "_wake_feedback_owner", lambda self: wakes.append(self.slug))
    return folder, httpd, tmp_path / "bus/review.ndjson", wakes


def publish(page):
    folder, httpd, *_ = page
    _, draft = _stage_round(folder, folder.parent)
    assert _ready(httpd, draft, [_card()])[0] == 200
    return cards(page)[-1]["id"]


def cards(page):
    return json.loads((page[0] / "comments.json").read_text())["anchors"]["d:q1"]


def post(page, path, **body):
    status, data = _reviewer_post(page[1], "/api/" + path, body)
    assert status in (200, 201), data
    return data


def send(page, keys, version="v1", sid="first-send"):
    return post(page, "rounds/submit", version=version, selection=keys, send_id=sid,
                receipt=[{"cat": "review", "label": "Original question?" if version == "v1" else "Ship?"}])


def assert_once(page):
    folder, _, bus, wakes = page
    [row] = _events(folder / "rounds.ndjson")
    [event] = _events(bus, "round_submitted")
    [push] = _events(bus, "session_push")
    assert row["version"] == event["version"] == "v1"
    assert push["owner_session"] == "session-owner" and push["owner_target"] == _target()
    assert push["delivery_id"] == event["round_id"] == row["id"]
    assert row["answers"] == event["answers"]
    assert row["send_id"] == "first-send"
    [visible] = review_history.review_history(folder, bus)["rounds"]
    assert visible["id"] == row["id"] and visible["receipt"] == row["receipt"]
    assert wakes == ["review"]
    return row


def test_delayed_send_excludes_newer_version_and_same_card_changes(page):
    a = post(page, "comments/prior/decision", verdict="accept")
    newer = publish(page)
    post(page, "comments/" + newer + "/decision", verdict="reject", text="private newer")
    post(page, "comments/prior/reply", text="private later")
    send(page, ["d:" + a["decision"]["id"]])
    row = assert_once(page)
    assert "private" not in json.dumps(row)
    old, new = cards(page)
    assert new["decision"]["round_pending"] and old["replies"][-1]["sent_at"] is None
    assert "private" not in json.dumps(sync_server.comment_view(old))


def test_moved_answer_keeps_original_prompt_and_can_retry_from_new_version(page):
    a = post(page, "comments/prior/decision", verdict="comment", text="answer")
    keys = ["d:" + a["decision"]["id"]]
    publish(page)
    first = send(page, keys)
    row = assert_once(page)
    assert row["answers"][0]["prompt"] == "Original question?"
    history = review_history.review_history(page[0], page[2])
    assert [v["version"] for v in history["versions"] if v["answers"]] == ["v1"]
    assert first["version"] == "v1"
    retry = send(page, keys, "v2", "second-send")
    assert retry["delivery_id"] == first["delivery_id"] and retry["send_id"] == "first-send"
    assert retry["version"] == "v1"
    assert_once(page)
    assert not any((c.get("decision") or {}).get("round_pending") for c in cards(page))


@pytest.mark.parametrize("phase", ["before-push", "before-history", "after-history", "after-save"])
def test_interrupt_publish_retry_and_later_note(page, monkeypatch, phase):
    folder, httpd, bus, wakes = page
    a = post(page, "comments/prior/decision", verdict="comment", text="original")
    keys = ["d:" + a["decision"]["id"]]
    handler = sync_server.AnnotateHandler
    obj, method = {
        "before-push": (sync_server, "_bus_append"), "before-history": (review_history, "save_round"),
        "after-history": (handler, "_settle_send"), "after-save": (handler, "_v2_save"),
    }[phase]
    original = getattr(obj, method)

    def interrupt(*args):
        if phase == "before-push" and args[-1]["event"] != "session_push":
            return original(*args)
        if phase == "after-save":
            original(*args)
        raise ConnectionResetError("synthetic interruption")

    with monkeypatch.context() as mp:
        mp.setattr(obj, method, interrupt)
        with pytest.raises(http.client.RemoteDisconnected):
            send(page, keys)
    assert not wakes
    rid = _events(bus, "round_submitted")[0]["round_id"]
    newer = publish(page)
    later = post(page, "comments/" + newer + "/reply", text="later")
    retry = send(page, keys, "v2", "retry-id")
    assert retry["delivery_id"] == rid and retry["delivery"] == "noop" and retry["version"] == "v1"
    assert "later" not in json.dumps(assert_once(page))
    assert not (folder / ".send-pending.json").exists()
    assert not cards(page)[-1]["replies"][-1]["sent_at"]
    send(page, list(sync_server._send_keys(later, {"reviewer@example.test"})), "v2", "later-send")
    first, second = _events(folder / "rounds.ndjson")
    assert first["id"] != second["id"] and second["version"] == "v2"
    assert [a["text"] for a in second["answers"]] == ["later"]
    assert len(_events(bus, "session_push")) == 2


def test_two_tabs_same_submission_dispatch_to_stub_once(page, estate):  # noqa: F811
    a = post(page, "comments/prior/decision", verdict="accept")
    keys = ["d:" + a["decision"]["id"]]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: send(page, keys), range(2)))
    assert sum(r["delivery"] == "noop" for r in results) == 1
    row = assert_once(page)
    estate["record"]["bus_file"] = str(page[2])
    estate["receipt"]["prompt"]["stages"] = ["input_accepted"]
    _dispatch(estate)
    [entry] = _dispatch(estate)["deliveries"]
    assert entry["id"] == row["id"] and entry["state"] == "accepted"
    [call] = _sends(estate)
    assert call[2:4] == ("--terminal", "terminal-owned")


def test_held_general_post_and_reissued_note(page):
    answer = post(page, "comments/prior/decision", verdict="accept")
    note = post(page, "comments/prior/reply", text="old note")
    keys = ["d:" + answer["decision"]["id"], "n:" + note["replies"][-1]["id"]]
    newer = publish(page)
    post(page, "comments/" + newer + "/reply", text="new note")
    gf = post(page, "comments", text="overall", anchor_id="general:v1", version="v1", draft_id="draft-001")
    keys.extend(sync_server._send_keys(gf, {"reviewer@example.test"}))
    send(page, keys)
    row = assert_once(page)
    assert [a["text"] for a in row["answers"]] == ["old note", "overall"]
    old, current = cards(page)
    assert old["replies"][-1]["sent_at"] and not current["replies"][-1]["sent_at"]
    assert "new note" not in json.dumps(sync_server.comment_view(current))


def test_stale_choice_and_edited_note_require_reconfirmation(page):
    answer = post(page, "comments/prior/decision", verdict="accept")
    key = "d:" + answer["decision"]["id"]
    note = post(page, "comments/prior/reply", text="first")["replies"][-1]
    conn = http.client.HTTPConnection("127.0.0.1", page[1].server_port, timeout=3)
    conn.request("PUT", "/api/comments/prior/replies/1", json.dumps({"ts": note["ts"], "text": "edited"}))
    with conn.getresponse() as resp:
        assert resp.status == 200
    conn.close()
    for keys in ([key, "n:" + note["id"]], [key]):
        if len(keys) == 1:
            post(page, "comments/prior/decision", verdict="reject")
        status, _ = _reviewer_post(page[1], "/api/rounds/submit", {"selection": keys, "send_id": "first-send",
                                    "receipt": [{"cat": "review", "label": "question"}]})
        assert status == 409
    assert not _events(page[2], "session_push") and not _events(page[0] / "rounds.ndjson")
    assert cards(page)[0]["decision"]["round_pending"]


def test_draft_replay_after_publication_and_same_words_as_new_activity(page):
    draft = {"draft_id": "shared-box", "text": "same words"}
    answer = post(page, "comments/prior/decision", verdict="comment", **draft)
    newer = publish(page)
    duplicate = post(page, "comments/" + newer + "/reply", **draft)
    assert duplicate["decision"]["id"] == answer["decision"]["id"]
    send(page, ["d:" + answer["decision"]["id"]])
    assert_once(page)
    again = post(page, "comments/" + newer + "/decision", verdict="comment", **draft)
    assert again["id"] == "prior"
    fresh = post(page, "comments/" + newer + "/decision", verdict="comment", draft_id="other-box", text="same words")
    send(page, ["d:" + fresh["decision"]["id"]], "v2", "different-send")
    assert len(_events(page[2], "session_push")) == 2


def test_comments_only_and_repeated_general_feedback(page):
    args = dict(anchor_id="general:v1", version="v1", text="overall", draft_id="same-draft")
    gf = post(page, "comments", **args)
    keys = list(sync_server._send_keys(gf, {"reviewer@example.test"}))
    publish(page)
    post(page, "comments", anchor_id="general:v2", version="v2", text="not confirmed")
    for sid in ("first-send", "retry-id"):
        assert post(page, "comments", **args)["id"] == gf["id"]
        ack = post(page, "push-session", version="v1", selection=keys, send_id=sid,
                   receipt=[{"cat": "review", "label": "General feedback", "answer": "overall"}])
        assert ack["version"] == "v1" and ack["send_id"] == "first-send"
    assert [a["text"] for a in assert_once(page)["answers"]] == ["overall"]


def test_only_named_library_revision_is_acknowledged(page):
    save_copy(page[0], {"blocks": [{"id": name, "title": name, "current": "base-" + name,
        "revisions": [{"id": "base-" + name, "created_at": "2026-10-02T00:00:00Z", "author": {"id": "agent:builder"},
                       "status": "draft", "delta": {"ops": [{"insert": "Current\n"}]}}]} for name in ("one", "two")]})
    for name in ("one", "two"):
        post(page, "copy/" + name + "/proposal", delta={"ops": [{"insert": name + "\n"}]},
             base_revision="base-" + name, request_id=str(uuid.uuid4()))
    key = "l:" + load_copy(page[0])["blocks"][0]["revisions"][-1]["id"]
    ack = post(page, "rounds/submit", version="v1", selection=[key], send_id="first-send",
               receipt=[{"cat": "library", "label": "one", "answer": "Edited"}])
    assert ack["selection"] == [key]
    assert [e["block_id"] for e in assert_once(page)["edits"]] == ["one"]
    assert [b["revisions"][-1]["round_pending"] for b in load_copy(page[0])["blocks"]] == [False, True]


def test_send_client_without_browser():
    subprocess.run(["node", str(Path(__file__).with_suffix(".mjs"))], check=True, timeout=10)
