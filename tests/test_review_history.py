"""Round history keeps actual answers across corrections, copies and bus pruning."""
import json

from test_decision_api import _call, _card, _events, _store
from test_decision_api import server as server

from agent_annotate import paths
from agent_annotate.review_history import latest_round, review_history, save_round


def test_submitted_snapshot_is_immutable_and_drafts_stay_unsubmitted(server):
    httpd, directory, bus = server
    _, card = _call(httpd, "POST", "/api/comments", _card(prompt="CHA-1: ship?"))
    _call(httpd, "POST", f"/api/comments/{card['id']}/decision", {"verdict": "accept", "text": "Only the tested change", "defer_push": True}, author="r@example.com")
    assert _call(httpd, "GET", "/api/history")[1]["rounds"] == []
    _, submitted = _call(httpd, "POST", "/api/rounds/submit", {"version": "v1"}, author="r@example.com")
    status, first = _call(httpd, "GET", "/api/history")
    assert status == 200 and len(first["rounds"]) == 1
    answer = first["rounds"][0]["answers"][0]
    assert answer["verdict"] == "accept" and answer["text"] == "Only the tested change"
    assert answer["prompt"] == "CHA-1: ship?"
    assert first["rounds"][0]["version"] == "v1"
    _call(httpd, "POST", f"/api/comments/{card['id']}/decision", {"verdict": "comment", "text": "Hold it instead", "defer_push": True}, author="r@example.com")
    assert _call(httpd, "GET", "/api/history")[1] == first
    bus.unlink()  # The page-local snapshot survives moving the bus away.
    assert _call(httpd, "GET", "/api/history")[1] == first
    store = _store(directory)
    assert store["anchors"]["s:a"][0]["decision"]["round_pending"] is True
    assert submitted["comment_count"] == 1


def test_a_retried_send_gets_the_round_it_recorded_and_never_delivers_twice(server):
    # #40059: the page retries a Send whose answer was lost, with the same send_id.
    httpd, directory, bus = server
    _, card = _call(httpd, "POST", "/api/comments", _card(prompt="CHA-1: ship?"))
    _call(httpd, "POST", f"/api/comments/{card['id']}/decision", {"verdict": "accept", "text": "Ship it", "defer_push": True}, author="r@example.com")
    send = {"version": "v1", "send_id": "send-retried-1"}
    _, first = _call(httpd, "POST", "/api/rounds/submit", send, author="r@example.com")
    status, again = _call(httpd, "POST", "/api/rounds/submit", send, author="r@example.com")
    assert status == 200 and again["already_sent"] is True and again["delivery_id"] == first["delivery_id"]
    assert again["comment_count"] == 1 and again["delivery"] != "noop"
    assert len(_events(bus, "round_submitted")) == 1 and len(_events(bus, "session_push")) == 1
    # Another Send with nothing pending is nothing to send, not a repeat.
    _, other = _call(httpd, "POST", "/api/rounds/submit", {"version": "v1", "send_id": "send-other-1"}, author="r@example.com")
    assert other["delivery"] == "noop" and "already_sent" not in other


def test_a_retried_send_with_a_save_since_is_the_recorded_round_and_the_save_waits(server):
    # em5q repair 2, F1: B saved between the two tries is not sent by the retry; it stays pending.
    httpd, directory, bus = server
    _, a = _call(httpd, "POST", "/api/comments", _card(prompt="CHA-1: ship?"))
    _, b = _call(httpd, "POST", "/api/comments", _card(anchor="s:b", prompt="CHA-2: hold?"))
    _call(httpd, "POST", f"/api/comments/{a['id']}/decision", {"verdict": "accept", "text": "Ship it", "defer_push": True}, author="r@example.com")
    send = {"version": "v1", "send_id": "send-retried-2"}
    _, first = _call(httpd, "POST", "/api/rounds/submit", send, author="r@example.com")
    _call(httpd, "POST", f"/api/comments/{b['id']}/decision", {"verdict": "reject", "text": "Hold it", "defer_push": True}, author="r@example.com")
    status, again = _call(httpd, "POST", "/api/rounds/submit", send, author="r@example.com")
    assert status == 200 and again["already_sent"] is True and again["delivery_id"] == first["delivery_id"]
    assert again["comment_count"] == 1
    assert len(_events(bus, "round_submitted")) == 1 and len(_events(bus, "session_push")) == 1
    assert _store(directory)["anchors"]["s:b"][0]["decision"]["round_pending"] is True
    # Another reviewer's Send that reuses the id is not his round.
    _, other = _call(httpd, "POST", "/api/rounds/submit", send, author="someone-else@example.com")
    assert "already_sent" not in other
    # His next Send takes B.
    _, nxt = _call(httpd, "POST", "/api/rounds/submit", {"version": "v1", "send_id": "send-next-2"}, author="r@example.com")
    assert nxt["comment_count"] == 1 and len(_events(bus, "round_submitted")) == 2


def test_history_read_does_not_mutate_comments_meta_or_pending_answers(server):
    httpd, directory, _ = server
    originals = {name: (directory / name).read_bytes() for name in ("comments.json", "current.meta.json")}
    assert _call(httpd, "GET", "/api/history")[0] == 200
    assert originals == {name: (directory / name).read_bytes() for name in originals}


def test_unknown_review_document_is_rejected_without_submitting(server):
    httpd, directory, bus = server
    _, card = _call(httpd, "POST", "/api/comments", _card())
    _call(httpd, "POST", f"/api/comments/{card['id']}/decision", {"verdict": "accept", "defer_push": True}, author="r@example.com")
    assert _call(httpd, "POST", "/api/rounds/submit", {"version": "v999"}, author="r@example.com")[0] == 400
    assert _events(bus, "round_submitted") == []
    assert not (directory / "rounds.ndjson").exists()
    assert _store(directory)["anchors"]["s:a"][0]["decision"]["round_pending"] is True


def test_legacy_round_uses_historical_choice_not_latest_or_pending(tmp_path):
    (tmp_path / "current.meta.json").write_text(json.dumps({"current": "v2", "history": [
        {"version": "v1", "ts": "2026-09-01T00:00:00Z"}, {"version": "v2", "ts": "2026-09-03T00:00:00Z"}]}))
    (tmp_path / "comments.json").write_text(json.dumps({"anchors": {"d:q1": [{"id": "q", "number": 1,
        "decision_history": [{"verdict": "reject", "text": "Earlier answer", "ts": "2026-09-02T00:00:00Z"}],
        "decision": {"verdict": "accept", "text": "Later draft", "round_pending": True, "ts": "2026-09-04T00:00:00Z"}}]}}))
    bus = tmp_path / "project/page.ndjson"
    bus.parent.mkdir()
    bus.write_text(json.dumps({"event": "round_submitted", "round_id": "one", "ts": "2026-09-02T00:01:00Z", "comment_ids": ["q"]}) + "\n")
    history = review_history(tmp_path, bus)
    assert history["rounds"][0]["version"] == "v1"
    assert history["rounds"][0]["answers"][0]["text"] == "Earlier answer"
    assert history["rounds"][0]["answers"][0]["prompt"] == ""  # Never invent an old prompt from the current question.
    archive = tmp_path / "archive/20261002/project"
    archive.mkdir(parents=True)
    bus.rename(archive / bus.name)
    assert review_history(tmp_path, bus, tmp_path / "archive") == history


def test_round_copy_and_retry_preserve_first_snapshot(tmp_path):
    (tmp_path / "current.meta.json").write_text('{"history": []}')
    first = {"id": "one", "ts": "2026-09-02T00:01:00Z", "answers": [{"text": "Original"}]}
    save_round(tmp_path, first)
    save_round(tmp_path, {**first, "answers": [{"text": "Changed"}]})
    assert review_history(tmp_path)["rounds"] == [first]


def test_versions_use_saved_files_and_ignore_path_injection(tmp_path):
    (tmp_path / "current.meta.json").write_text(json.dumps({"current": "v1", "history": [
        {"version": "v1", "label": "Original"}, {"version": "v2"}, {"version": "../outside"}]}))
    (tmp_path / "versions").mkdir()
    (tmp_path / "versions/v1.html").write_text('Original document')
    versions = review_history(tmp_path)["versions"]
    assert len(versions) == 2 and versions[0]["available"] and not versions[1]["available"]
    outside = tmp_path.parent / "outside.html"
    outside.write_text("Outside the review")
    (tmp_path / "versions/v2.html").symlink_to(outside)
    assert review_history(tmp_path)["versions"][1]["available"] is False


def test_send_with_answers_and_general_feedback_wakes_the_owner_once(server):
    # Chang, 2026-10-10: general feedback sent with answers arrived as two
    # prompts (the round, then a push of the new comment).
    httpd, directory, bus = server
    _, card = _call(httpd, "POST", "/api/comments", _card(prompt="Ship?"))
    _call(httpd, "POST", f"/api/comments/{card['id']}/decision", {"verdict": "accept", "defer_push": True}, author="r@example.com")
    _, general = _call(httpd, "POST", "/api/comments",
                       {"anchor_id": "general:v1", "text": "Overall: ship it", "version": "v1"}, author="r@example.com")
    status, submitted = _call(httpd, "POST", "/api/rounds/submit", {"version": "v1"}, author="r@example.com")
    assert status == 200 and set(submitted["comment_ids"]) == {card["id"], general["id"]}
    pushes = _events(bus, "session_push")
    assert len(pushes) == 1 and set(pushes[0]["comment_ids"]) == {card["id"], general["id"]}
    # Nothing is left for a separate push: an older chrome's second call is a no-op.
    assert _call(httpd, "POST", "/api/push-session", {}, author="r@example.com")[1]["flagged_count"] == 0
    assert len(_events(bus, "session_push")) == 1
    answers = _call(httpd, "GET", "/api/history")[1]["rounds"][0]["answers"]
    assert [a["text"] for a in answers if a["comment_id"] == general["id"]] == ["Overall: ship it"]


def test_a_round_with_nothing_else_pending_still_carries_new_comments(server):
    # The chrome skips its push when it sends a round; if the server finds no
    # pending answer (sent elsewhere, discarded), the general feedback still goes.
    httpd, _directory, bus = server
    _, general = _call(httpd, "POST", "/api/comments",
                       {"anchor_id": "general:v1", "text": "Overall: ship it", "version": "v1"}, author="r@example.com")
    status, submitted = _call(httpd, "POST", "/api/rounds/submit", {"version": "v1"}, author="r@example.com")
    assert status == 200 and submitted["comment_ids"] == [general["id"]]
    assert [p["comment_ids"] for p in _events(bus, "session_push")] == [[general["id"]]]


def test_sent_plain_feedback_has_a_stable_historical_snapshot(server):
    httpd, directory, _ = server
    _, comment = _call(httpd, "POST", "/api/comments", {"anchor_id": "s:home", "text": "Tighten the spacing"}, author="r@example.com")
    assert _call(httpd, "POST", "/api/push-session", {}, author="r@example.com")[0] == 200
    history = _call(httpd, "GET", "/api/history")[1]
    assert history["rounds"][0]["answers"][0]["text"] == "Tighten the spacing"
    assert history["rounds"][0]["answers"][0]["verdict"] == "comment"
    _call(httpd, "PUT", f"/api/comments/{comment['id']}", {"text": "Changed later"}, author="r@example.com")
    assert _call(httpd, "GET", "/api/history")[1] == history


def test_latest_round_is_the_newest_send_with_content_and_its_paired_records():
    rounds = [{"id": "empty", "answers": []},
              {"id": "push", "send_id": "s2", "kind": "push", "receipt": [{"label": "a"}]},
              {"id": "older", "send_id": "s1", "answers": [{"verdict": "accept"}]},
              {"id": "round", "send_id": "s2", "answers": [{"verdict": "accept"}]}]
    assert [r["id"] for r in latest_round({"rounds": rounds})["rounds"]] == ["push", "round"]
    assert latest_round({"rounds": [{"id": "empty"}]}) == {"rounds": []}


def test_history_latest_query_matches_full_history_projection(server, monkeypatch):
    httpd, directory, bus = server
    v1, v2, sent, v3, empty = (f"2026-10-0{day}T00:00:00Z" for day in range(1, 6))
    meta = directory / "current.meta.json"
    meta.write_text(json.dumps({"current": "v3", "history": [
        {"version": version, "ts": ts} for version, ts in [("v1", v1), ("v2", v2), ("v3", v3)]]}))
    store = directory / "comments.json"
    answer = {"verdict": "reject", "text": "Earlier answer", "ts": v2}
    comments = {"anchors": {"d:q1": [{"id": "q", "number": 1, "decision_history": [answer],
        "decision": {"verdict": "accept", "text": "Later draft", "ts": sent, "round_pending": True}}]}}
    store.write_text(json.dumps(comments))
    save_round(directory, {"id": "snapshot", "send_id": "send", "ts": sent, "answers": [{"text": "Sent"}]})
    save_round(directory, {"id": "receipt", "send_id": "send", "ts": sent, "receipt": [{"label": "Pushed"}]})
    save_round(directory, {"id": "empty", "ts": empty, "answers": []})
    bus.parent.mkdir()
    legacy = {"event": "round_submitted", "round_id": "legacy", "ts": v2, "comment_ids": ["q"]}
    duplicate = {**legacy, "round_id": "snapshot", "ts": empty, "note": "Superseded by the snapshot"}
    bus.write_text("\n".join(map(json.dumps, (legacy, duplicate))) + "\n")
    archive = directory / "archive"
    monkeypatch.setattr(paths, "BUS_ARCHIVE_ROOT", archive)

    def latest():
        status, result = _call(httpd, "GET", "/api/history?latest=1")
        assert status == 200
        assert result == latest_round(_call(httpd, "GET", "/api/history")[1])
        return result["rounds"]

    assert [round_["id"] for round_ in latest()] == ["snapshot", "receipt"]
    archived_bus = archive / "20261005" / bus.parent.name / bus.name
    archived_bus.parent.mkdir(parents=True)
    archived_bus.write_text(json.dumps({**legacy, "round_id": "newest", "ts": v3}) + "\n")
    newest, = latest()
    assert (newest["id"], newest["version"], newest["answers"][0]["text"]) == ("newest", "v3", "Earlier answer")
    answer["text"] = "Corrected answer"
    store.write_text(json.dumps(comments))
    assert latest()[0]["answers"][0]["text"] == "Corrected answer"
    meta.write_text(meta.read_text().replace('"version": "v3"', '"version": "v4"'))
    assert latest()[0]["version"] == "v4"
