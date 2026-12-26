"""A review round is visible once, only after its page and cards are ready."""
import argparse
import contextlib
import gzip
import http.client
import http.server
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent_annotate import cli, pagegen, sync_server
from agent_annotate.paths import WEB_DIR
from agent_annotate.review_versions import fingerprint, read_draft


def _page(tmp_path):
    directory = tmp_path / 'review'
    (directory / 'versions').mkdir(parents=True)
    (directory / 'versions/v1.html').write_text('<p data-anchor-id="s:old">Old</p>')
    (directory / 'current.html').symlink_to('versions/v1.html')
    (directory / 'current.meta.json').write_text(json.dumps({
        'current': 'v1', 'history': [{'version': 'v1', 'label': 'Old'}]}))
    (directory / 'comments.json').write_text(json.dumps({
        'schema_version': 2, 'anchors': {}, 'archived': {}}))
    return directory


def test_failing_card_never_makes_version_current(tmp_path, monkeypatch):
    directory = _page(tmp_path)
    source = tmp_path / 'page.md'
    source.write_text('---\ntitle: Next\n---\n\n## Evidence\n\nReady.\n\n```cards\n' + json.dumps([{'anchor_id': 'd:q1', 'number': 1, 'decision_request': {'prompt': 'Ship?', 'context': 'Ready', 'recommendation': 'yes', 'options': [{'id': 'yes', 'label': 'Yes', 'consequence': 'Ship'}, {'id': 'no', 'label': 'No', 'consequence': 'Wait'}], 'evidence': [{'anchor': 's:evidence', 'label': 'Proof'}]}}]) + '\n```\n')
    monkeypatch.setattr(cli, '_slug_project', lambda *a: ('test', 'review'))
    monkeypatch.setattr('agent_annotate.workspace.duplicate_page', lambda *a: None)
    monkeypatch.setattr(pagegen, '_call_publish', lambda *a: 0)
    monkeypatch.setattr(pagegen, '_call_ask', lambda *a: 2)
    args = argparse.Namespace(slug_dir=str(directory), from_file=str(source),
        version='v2', label='Next', project='test', publish=True, ask=True)
    assert pagegen.cmd_new(args) == 2
    assert cli._read_meta(directory)['current'] == 'v1'
    assert [h['version'] for h in cli._read_meta(directory)['history']] == ['v1']
    assert (directory / 'current.html').resolve().name == 'v1.html'


def test_republish_of_shown_version_is_refused(tmp_path, capsys):
    directory = _page(tmp_path)
    assert cli.cmd_publish_version(argparse.Namespace(
        slug_dir=str(directory), version='v1', label='Changed', project='test')) != 0
    assert 'v2' in capsys.readouterr().err
    assert cli._read_meta(directory)['history'][0]['label'] == 'Old'


def test_fix_flag_is_staged_for_the_ready_transaction(tmp_path):
    directory = _page(tmp_path)
    source = tmp_path / 'page.md'
    source.write_text('---\ntitle: Follow-up\n---\n\n## Fix\n\nCorrected.\n')
    result = pagegen.generate(source, directory, 'v2', fixes='v1')
    assert result['fixes'] == 'v1'



@pytest.fixture
def round_server(tmp_path):
    directory = _page(tmp_path)
    handler = sync_server.make_handler(artifact_dir=directory, public_base_path='',
        slug='review', bus_dir=tmp_path / 'bus', skill_dir=WEB_DIR)
    for port in range(18750, 18800):
        try:
            httpd = http.server.ThreadingHTTPServer(('127.0.0.1', port), handler)
            break
        except OSError:
            continue
    else:
        pytest.fail('no sandbox port available')
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield directory, httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(2)


def _http(server, method, path, body=None):
    conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
    conn.request(method, path, body=json.dumps(body) if body is not None else None,
        headers={'X-Annotate-Agent': 'agent:test', 'Content-Type': 'application/json'})
    response = conn.getresponse()
    status, raw = response.status, response.read()
    conn.close()
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw


def _stage_round(directory, tmp_path, fixes=None, cards=None):
    source = tmp_path / 'round.md'
    source.write_text('---\ntitle: Round\n---\n\n## Evidence\n\nReady.\n\n```cards\n' + json.dumps([_card()] if cards is None else cards) + '\n```\n')
    result = pagegen.generate(source, directory, 'v2', fixes=fixes)
    draft = read_draft(directory, 'v2')
    draft.update(verified=True, fingerprint=fingerprint(directory, 'v2'))
    sync_server._atomic_write_json(directory / '.review-drafts/v2.json', draft)
    return result, draft


def _ready(httpd, draft, items):
    return _http(httpd, 'POST', '/api/comments/batch', {
        'items': items, 'idempotency': 'anchor',
        'publish_version': {'version': 'v2', 'preview': draft['preview']}})


def _card(number=1):
    return {'anchor_id': f'd:q{number}', 'version': 'v2', 'number': number, 'text': 'Ship?',
        'decision_request': {'prompt': 'Ship?', 'context': 'Ready', 'recommendation': 'yes',
            'options': [{'id': 'yes', 'label': 'Yes', 'consequence': 'Ship'},
                        {'id': 'no', 'label': 'No', 'consequence': 'Wait'}],
            'evidence': [{'anchor': 's:evidence', 'label': 'Proof'}]}}


def test_ready_fix_round_trips_in_metadata_api(round_server, tmp_path):
    directory, httpd = round_server
    meta = cli._read_meta(directory)
    meta['owner'] = {'owner_session': 'coordinator'}
    (directory / 'current.meta.json').write_text(json.dumps(meta))
    _, draft = _stage_round(directory, tmp_path, fixes='v1')
    assert _ready(httpd, draft, [_card()])[0] == 200
    status, meta = _http(httpd, 'GET', '/current.meta.json')
    assert status == 200
    assert meta['current'] == 'v2'
    assert meta['history'][-1]['fixes'] == 'v1'
    events = [json.loads(line) for line in (tmp_path / 'bus/review.ndjson').read_text().splitlines()]
    assert [e['owner_session'] for e in events if e['event'] == 'version_published'] == ['coordinator']
    assert not any(k in meta['history'][-1] for k in ('preview', 'verified', 'fingerprint'))
    assert _http(httpd, 'GET', '/comments.json')[1]['anchors']['d:q1'][0]['version'] == 'v2'
    assert _ready(httpd, draft, [_card()])[0] == 409


@pytest.mark.parametrize("same", [True, False], ids=["same-question", "consequence-changed"])
def test_reissued_number_carries_private_notes_and_a_pending_choice_only_to_the_same_question(round_server, tmp_path, same):
    # em5q: FLD v2237 showed five unchanged questions as unanswered; the choices made on v2235 stayed there.
    directory, httpd = round_server
    prior = dict(_card(), id="prior", version="v1", author="agent:test", status="open",
                 decision={"verdict": "select", "option_id": "yes", "text": "Yes", "by": "reviewer@example.com",
                           "ts": "2026-11-10T01:00:00Z", "round_pending": True,
                           "evidence": {"version": "v1", "view_revision": "r1"}},
                 replies=[{"author": author, "ts": "2026-11-10T01:00:00Z", "text": text, "sent_at": None}
                          for author, text in [("reviewer@example.com", "☑ Selected: Yes"),
                                               ("reviewer@example.com", "PRIVATE first note"),
                                               ("reviewer@example.com", "PRIVATE second note")]])  # em5q S3: another reviewer's note keeps the choice back
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [prior]}, "archived": {}}))
    card = _card()
    if not same:
        card["decision_request"]["options"][0]["consequence"] = "Ship to production"
    _, draft = _stage_round(directory, tmp_path, cards=[card])
    assert _ready(httpd, draft, [card])[0] == 200
    stored = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"]
    old, fresh = stored
    if same:  # the choice moves, with its own evidence record (the version and view it was made on)
        assert fresh["decision"] == prior["decision"]
        assert sorted(r["text"] for r in fresh["replies"]) == sorted(r["text"] for r in prior["replies"])
        assert not old.get("decision") and old["replies"] == []
    else:  # a changed question keeps the choice with the evidence it answered
        assert old["decision"] == prior["decision"]
        assert old["replies"] == prior["replies"][:1]
        assert fresh["replies"] == prior["replies"][1:]
        assert not fresh.get("decision")
    assert "PRIVATE" not in json.dumps(_http(httpd, "GET", "/api/comments")[1])


@pytest.mark.parametrize("change", ["none", "consequence", "evidence on both", "evidence added"])
def test_a_carried_pending_choice_is_sent_once_from_the_newer_copy(round_server, tmp_path, change):
    directory, httpd = round_server
    same = change != "consequence"  # agent-annotate-2t43: the evidence line is no part of the question
    prior = dict(_card(), id="prior", version="v1", author="agent:test", status="open")
    if change == "evidence on both":
        prior["decision_request"]["keep_evidence"] = True
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [prior]}, "archived": {}}))
    assert _reviewer_post(httpd, "/api/comments/prior/decision",
                          {"verdict": "select", "option_id": "yes", "text": "Yes", "defer_push": True})[0] == 200
    card = _card()
    if change == "consequence":
        card["decision_request"]["options"][0]["consequence"] = "Ship to production"
    elif change != "none":
        card["decision_request"]["keep_evidence"] = True
    _, draft = _stage_round(directory, tmp_path, cards=[card])
    assert _ready(httpd, draft, [card])[0] == 200
    status, sent = _reviewer_post(httpd, "/api/rounds/submit")
    assert status == 200 and len(sent["comment_ids"]) == 1
    old, fresh = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"]
    holder = fresh if same else old
    assert sent["comment_ids"] == [holder["id"]]
    assert holder["decision"]["option_id"] == "yes" and not holder["decision"].get("round_pending")


def _answered_prior(round_pending=False, **request):
    card = _card()
    decision = {"id": "d1", "verdict": "select", "option_id": "yes", "text": "Yes", "by": "reviewer@example.com",
                "ts": "2026-11-10T01:00:00Z"}
    if round_pending:  # the unproxied test server's reviewer is "anonymous"
        decision.update(round_pending=True, by="anonymous")
    prior = dict(card, id="prior", version="v1", author="agent:test", status="open", decision=decision,
                 decision_request={**card["decision_request"], **request})
    if not round_pending:
        prior.update(flagged_for_session=True, flagged_at="2026-11-10T01:01:00Z", flagged_by="reviewer@example.com")
    return prior


def _publish_over(round_server, tmp_path, prior):
    directory, httpd = round_server
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [prior]}, "archived": {}}))
    _, draft = _stage_round(directory, tmp_path)
    assert _ready(httpd, draft, [_card()])[0] == 200
    return json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"]


def _reviewer_post(httpd, path, body=None):
    conn = http.client.HTTPConnection('127.0.0.1', httpd.server_port, timeout=5)
    conn.request('POST', path, body=json.dumps(body or {}), headers={'Content-Type': 'application/json'})
    response = conn.getresponse()
    status, payload = response.status, json.loads(response.read())
    conn.close()
    return status, payload


@pytest.mark.parametrize("label", ["Proof", "Proof, 12 cards"])
def test_a_new_version_keeping_an_answered_number_keeps_the_answer(round_server, tmp_path, label):
    # agent-annotate-11r: FLD #39109 answered in v999 came back undecided in v1000.
    prior = _answered_prior(evidence=[{"anchor": "s:evidence", "label": label}])
    prior["decision"]["ts"] = prior["flagged_at"] = "2099-01-01T00:00:00Z"  # inside v2's history interval
    old, fresh = _publish_over(round_server, tmp_path, prior)
    assert fresh["version"] == "v2" and fresh["decision"] == {**prior["decision"], "inherited": True}
    assert old["decision"] == prior["decision"]
    assert not sync_server._comment_needs_push(fresh)
    from agent_annotate.review_history import review_history
    answers = [a for v in review_history(round_server[0])["versions"] for a in v["answers"]]
    assert [a["comment_id"] for a in answers] == ["prior"]


def test_the_newer_copy_follows_the_resolution_of_the_answer_it_shows(round_server, tmp_path):
    _, fresh = _publish_over(round_server, tmp_path, _answered_prior())
    code, _ = _http(round_server[1], "PUT", "/api/comments/prior", {
        "status": "resolved_in_version", "resolved_in_version": "v2", "resolution_anchor_id": "s:evidence"})
    assert code == 200
    _, fresh = json.loads((round_server[0] / "comments.json").read_text())["anchors"]["d:q1"]
    assert fresh["status"] == "resolved_in_version" and fresh["resolved_in_version"] == "v2"


def test_publishing_an_answered_number_over_many_versions_leaves_one_open_copy(round_server, tmp_path):
    # agent-annotate-4jz7: one answered card left in FLD's source for 104 versions made 104 open copies.
    directory, httpd = round_server
    prior = _answered_prior()  # the choice's own message is not a follow-up
    prior["replies"] = [{"author": "reviewer@example.com", "ts": prior["decision"]["ts"], "text": "☑ Selected: Yes"}]
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [prior]}, "archived": {}}))
    source = tmp_path / "round.md"
    source.write_text("---\ntitle: Round\n---\n\n## Evidence\n\nReady.\n\n```cards\n" + json.dumps([_card()]) + "\n```\n")
    for version in ("v2", "v3", "v4", "v5"):
        pagegen.generate(source, directory, version)
        draft = read_draft(directory, version)
        draft.update(verified=True, fingerprint=fingerprint(directory, version))
        sync_server._atomic_write_json(directory / f".review-drafts/{version}.json", draft)
        assert _http(httpd, "POST", "/api/comments/batch", {
            "items": [{**_card(), "version": version}], "idempotency": "anchor",
            "publish_version": {"version": version, "preview": draft["preview"]}})[0] == 200
    copies = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"]
    assert [(c["version"], c["status"]) for c in copies] == [
        ("v1", "addressed_by_agent"), ("v2", "addressed_by_agent"), ("v3", "addressed_by_agent"),
        ("v4", "addressed_by_agent"), ("v5", "open")]
    assert all(c["decision"]["option_id"] == "yes" for c in copies)  # every copy still shows the answer
    assert copies[-1]["decision"].get("inherited") and not sync_server._comment_needs_push(copies[-1])


@pytest.mark.parametrize("ts", ["2026-11-10T02:00:00Z", "2026-11-10T01:00:00Z"])  # later, or the same second
def test_a_follow_up_sent_after_the_answer_keeps_the_older_copy_waiting(round_server, tmp_path, ts):
    prior = _answered_prior()
    prior.update(response_text="Shipped in v1.", replies=[
        {"author": "reviewer@example.com", "ts": prior["decision"]["ts"], "text": "☑ Selected: Yes"},
        {"author": "reviewer@example.com", "ts": ts, "text": "Check the logs too", "sent_at": "2026-11-10T02:01:00Z"}])
    old, fresh = _publish_over(round_server, tmp_path, prior)
    assert old["status"] == "open" and old["response_text"] == "Shipped in v1."
    assert fresh["decision"]["option_id"] == "yes"


@pytest.mark.parametrize("change", [
    {"options": [{"id": "yes", "label": "Yes", "consequence": "Ship"}, {"id": "yes", "label": "Yes", "consequence": "Ship"},
                 {"id": "no", "label": "No", "consequence": "Wait"}]},
    {"prompt": "Ship last week's build?"},
    {"options": [{"id": "yes", "label": "Yes", "consequence": "Ship next month"},
                 {"id": "no", "label": "No", "consequence": "Wait"}]},
    {"consequences": {"accept": "Ship to production"}},
    {"item_id": "another-plan", "catalog": True},
])
def test_a_new_version_asking_a_changed_question_under_the_number_asks_again(round_server, tmp_path, change):
    _, fresh = _publish_over(round_server, tmp_path, _answered_prior(**change))
    assert not fresh.get("decision")


@pytest.mark.parametrize("snapshot", [True, False])
def test_a_discarded_answer_is_not_carried_to_the_new_version(round_server, tmp_path, snapshot):
    prior = _answered_prior()
    for key in ("flagged_for_session", "flagged_at", "flagged_by"):
        prior.pop(key)
    if snapshot:  # pre-snapshot stores left a discarded first pick unmarked
        prior["agent_snapshot"] = {k: v for k, v in prior.items() if k != "decision"}
    _, fresh = _publish_over(round_server, tmp_path, prior)
    assert not fresh.get("decision")


def test_a_discarded_first_pick_stays_hidden_after_a_note_is_sent_and_never_carries(round_server, tmp_path):
    directory, httpd = round_server
    prior = dict(_card(), id="prior", version="v1", author="agent:test", status="open")
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [prior]}, "archived": {}}))
    assert _reviewer_post(httpd, "/api/comments/prior/decision",
                          {"verdict": "select", "option_id": "yes", "text": "Yes", "defer_push": True})[0] == 200
    assert _reviewer_post(httpd, "/api/rounds/discard")[0] == 200
    assert _reviewer_post(httpd, "/api/comments/prior/reply", {"text": "a note"})[0] in (200, 201)
    assert _reviewer_post(httpd, "/api/rounds/submit")[0] == 200
    stored = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"][0]
    assert stored["decision"]["option_id"] == "yes" and not sync_server._sent_decision(stored)
    _, draft = _stage_round(directory, tmp_path)
    assert _ready(httpd, draft, [_card()])[0] == 200
    _, fresh = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"]
    assert not fresh.get("decision")


def test_an_inherited_answer_is_visible_to_the_agent_past_unsent_notes():
    answered = _answered_prior()
    card = dict(_card(), id="new", version="v2", status="open",
                agent_snapshot={"id": "new", "status": "open", "decision": None, "replies": []},
                replies=[{"author": "reviewer@example.com", "ts": "2026-11-10T02:00:00Z", "text": "PRIVATE", "sent_at": None},
                         {"author": "reviewer@example.com", "ts": "2026-11-10T00:30:00Z", "text": "legacy note"}])
    assert sync_server._share_answer(answered, card)
    view = sync_server.comment_view(card)
    assert view["decision"] == {**answered["decision"], "inherited": True} and "PRIVATE" not in json.dumps(view)
    assert sync_server._unsent_notes(card) == ["PRIVATE", "legacy note"]


def test_an_inherited_answer_goes_beneath_an_unsent_draft():
    answered = _answered_prior()
    draft = {"verdict": "comment", "text": "Maybe", "by": "reviewer@example.com", "ts": "2026-11-10T02:00:00Z",
             "round_pending": True}
    card = dict(_card(), id="new", version="v2", status="open", decision=dict(draft))
    assert sync_server._share_answer(answered, card)
    assert card["decision"] == draft
    assert sync_server.comment_view(card)["decision"] == {**answered["decision"], "inherited": True}


def test_a_discarded_pick_on_the_newer_copy_still_takes_the_sent_answer():
    prior = _answered_prior(round_pending=True)
    newer = dict(_card(), id="new", version="v2", status="open", author="agent:test", origin_id="prior",
                 decision={"verdict": "select", "option_id": "no", "by": "anonymous", "ts": "2026-11-10T00:00:00Z"},
                 agent_snapshot={"id": "new", "status": "open", "decision": None})
    store = {"anchors": {"d:q1": [prior, newer]}}
    assert sync_server._unanswered_copies(store, prior, {"v1": 0, "v2": 1}) == [newer]
    assert sync_server._unanswered_copies(store, prior, {"v2": 0, "v1": 1}) == []  # v2 went up first


@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/comments/prior/push"])
def test_an_answer_sent_on_the_older_copy_answers_the_newer_one(round_server, tmp_path, send):
    # FLD #39118: picked in v1004, v1005 published before Send, then answered again.
    # em5q: a pick made before the publication now moves with it (above); one made on
    # the older copy still on screen after it is shared at Send (FLD v2235/v2236).
    _, fresh = _publish_over(round_server, tmp_path, dict(_card(), id="prior", version="v1", author="agent:test", status="open"))
    assert not fresh.get("decision")
    assert _reviewer_post(round_server[1], "/api/comments/prior/decision",
                          {"verdict": "select", "option_id": "yes", "text": "Yes", "defer_push": True})[0] == 200
    status, sent = _reviewer_post(round_server[1], send)
    assert status == 200 and sent.get("undecided_ids", []) == []
    old, fresh = json.loads((round_server[0] / "comments.json").read_text())["anchors"]["d:q1"]
    assert fresh["decision"] == {**old["decision"], "inherited": True} and not fresh["decision"].get("round_pending")
    assert fresh["flagged_at"] == old["flagged_at"] and fresh["delivery_id"] == old["delivery_id"]


@pytest.mark.parametrize("with_id", [True, False])
def test_a_changed_answer_sent_on_the_older_copy_replaces_the_inherited_one(round_server, tmp_path, with_id):
    prior = _answered_prior()
    prior["decision"]["by"] = "anonymous"
    if not with_id:  # a reply-made answer has no id
        prior["decision"].pop("id")
    _, fresh = _publish_over(round_server, tmp_path, prior)
    assert fresh["decision"]["option_id"] == "yes"
    httpd = round_server[1]
    assert _reviewer_post(httpd, "/api/comments/prior/decision",
                          {"verdict": "select", "option_id": "no", "text": "No", "defer_push": True})[0] == 200
    assert _reviewer_post(httpd, "/api/rounds/submit")[0] == 200
    old, fresh = json.loads((round_server[0] / "comments.json").read_text())["anchors"]["d:q1"]
    assert old["decision"]["option_id"] == "no" and fresh["decision"] == {**old["decision"], "inherited": True}


def test_an_answer_sent_on_the_newer_copy_leaves_the_older_one_alone(round_server, tmp_path):
    prior = _answered_prior()
    prior["decision"]["by"] = "anonymous"
    _, fresh = _publish_over(round_server, tmp_path, prior)
    httpd = round_server[1]
    assert _reviewer_post(httpd, f"/api/comments/{fresh['id']}/decision",
                          {"verdict": "select", "option_id": "no", "text": "No", "defer_push": True})[0] == 200
    assert _reviewer_post(httpd, "/api/rounds/submit")[0] == 200
    old, fresh = json.loads((round_server[0] / "comments.json").read_text())["anchors"]["d:q1"]
    assert old["decision"] == prior["decision"] and fresh["decision"]["option_id"] == "no"


@pytest.mark.parametrize("confirmed", [False, True])
def test_carrying_a_text_answer_keeps_already_sent_replies_from_the_same_second(confirmed):
    decision = {"verdict": "comment", "text": "PRIVATE", "round_pending": True,
                "by": "reviewer@example.com", "ts": "2026-11-10T01:00:00Z"}
    sent = {"author": decision["by"], "ts": decision["ts"], "text": "💬 Answer in words: PRIVATE",
            "sent_at": "2026-11-10T01:00:00Z"}
    pending = {**sent, "sent_at": None}
    prior = {"id": "old", "number": 1, "author": "agent:test", "decision": decision, "replies": [sent, pending]}
    if confirmed:
        prior["agent_snapshot"] = {"status": "user_confirmed", "decision": {"verdict": "accept"}}
    fresh = {"id": "new", "number": 1, "version": "v2", "author": "agent:test"}
    sync_server._carry_unsent_feedback(prior, fresh)
    assert prior["replies"] == [sent]
    if confirmed:
        assert prior["status"] == "user_confirmed" and prior["decision"] == {"verdict": "accept"}
    else:
        assert not prior.get("decision")
    assert fresh["replies"] == [pending]
    assert fresh["decision"] == decision
    assert "PRIVATE" not in json.dumps(fresh["agent_snapshot"])


# em5q, repair 1: the newest unsent answer wins; holds and resolutions stay.
def _copy(cid, ts, verdict, text, option=None, number=1, **extra):
    decision = {"verdict": verdict, "text": text, "by": "anonymous", "ts": ts, "round_pending": True}
    if option:
        decision["option_id"] = option
    return {**_card(number), "id": cid, "version": "v1", "author": "agent:test", "status": "open", "decision": decision, **extra}


@pytest.mark.parametrize("verdict", ["comment", "select"], ids=["words", "choice"])
def test_only_the_newest_unsent_answer_carries_to_the_new_copy(round_server, tmp_path, verdict):
    directory, httpd = round_server
    older = _copy("first", "2026-11-10T01:00:00Z", verdict, "Older answer", "yes" if verdict == "select" else None)
    newer = _copy("second", "2026-11-10T02:00:00Z", verdict, "Newer answer", "no" if verdict == "select" else None,
                  origin_id="first")
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [older, newer]}, "archived": {}}))
    _, draft = _stage_round(directory, tmp_path)
    assert _ready(httpd, draft, [_card()])[0] == 200
    first, second, fresh = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"]
    assert (fresh.get("decision") or {}).get("text") == "Newer answer", (first.get("decision"), second.get("decision"), fresh.get("decision"))
    assert first["decision"]["text"] == "Older answer" and first["decision"]["round_pending"]
    assert not second.get("decision")


def test_carrying_a_choice_keeps_the_resolution_of_the_card_it_leaves(round_server, tmp_path):
    prior = _copy("prior", "2026-11-10T01:00:00Z", "select", "Yes", "yes", status="addressed_by_agent",
                  response_text="Shipped in build 12.")
    old, fresh = _publish_over(round_server, tmp_path, prior)
    assert fresh["decision"]["option_id"] == "yes"
    assert (old["status"], old["response_text"]) == ("addressed_by_agent", "Shipped in build 12.")


@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/push-session"])
def test_a_held_card_is_held_in_every_copy(round_server, tmp_path, send):
    directory, httpd = round_server
    old = dict(_card(), id="old", version="v1", author="agent:test", status="addressed_by_agent")
    new = _copy("new", "2026-11-10T01:00:00Z", "select", "Yes", "yes", origin_id="old")  # the choice carried from "old"
    other = _copy("other", "2026-11-10T01:00:00Z", "comment", "Other words", number=2)
    if send == "/api/push-session":  # pushed comments: notes on open cards
        for c in (new, other):
            c.pop("decision")
            c["replies"] = [{"author": "anonymous", "ts": "2026-11-10T01:00:00Z", "text": "A note", "sent_at": None}]
    (directory / "comments.json").write_text(json.dumps(
        {"schema_version": 2, "anchors": {"d:q1": [old, new], "d:q2": [other]}, "archived": {}}))
    status, sent = _reviewer_post(httpd, send, {"held": ["old"]})
    assert status == 200 and sent["comment_ids"] == ["other"], sent


def test_a_held_reopening_waits_for_the_next_send(round_server):
    directory, httpd = round_server
    def finding(cid, n):
        return dict(_card(), id=cid, version="v1", author="agent:test", number=n, category="findings", anchor_id=f"finding:{n}", finding={"set": "design", "title": cid},
                    round_pending=True, reopened=[{"by": "anonymous", "ts": "2026-11-10T01:00:00Z", "text": "Still wrong " + cid}])
    (directory / "comments.json").write_text(json.dumps(
        {"schema_version": 2, "anchors": {"finding:1": [finding("held", 1)], "finding:2": [finding("other", 2)]}, "archived": {}}))
    for body, went in (({"held": ["held"]}, ["other"]), ({}, ["held"])):
        status, sent = _reviewer_post(httpd, "/api/rounds/submit", body)
        assert status == 200 and sent["comment_ids"] == went, sent
        last = json.loads((directory / "rounds.ndjson").read_text().splitlines()[-1])
        assert [a["text"] for a in last["answers"]] == ["Still wrong " + went[0]]


# em5q, repair 2.
@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/push-session"])
def test_a_held_archived_card_holds_its_active_copy(round_server, tmp_path, send):
    directory, httpd = round_server
    old = dict(_card(), id="old", version="v1", author="agent:test", status="archived")
    new = _copy("new", "2026-11-10T01:00:00Z", "select", "Yes", "yes", origin_id="old")
    other = _copy("other", "2026-11-10T01:00:00Z", "comment", "Other words", number=2)
    if send == "/api/push-session":
        for c in (new, other):
            c.pop("decision")
            c["replies"] = [{"author": "anonymous", "ts": "2026-11-10T01:00:00Z", "text": "A note", "sent_at": None}]
    (directory / "comments.json").write_text(json.dumps(
        {"schema_version": 2, "anchors": {"d:q1": [new], "d:q2": [other]}, "archived": {"d:q1": [old]}}))
    status, sent = _reviewer_post(httpd, send, {"held": ["old"]})
    assert status == 200 and sent["comment_ids"] == ["other"] and sent["held_ids"] == ["new", "old"], sent


def _stored(directory, anchor="d:q1"):
    return json.loads((directory / "comments.json").read_text())["anchors"][anchor]


@pytest.mark.parametrize("answered", [False, True], ids=["note", "via-reply"])
def test_the_same_unsent_reply_again_is_that_reply(round_server, answered):
    directory, httpd = round_server
    card = dict(_card(), id="q", version="v1", author="agent:test", status="open")
    if not answered:  # a note on an answered card; otherwise the reply becomes the answer (via: reply)
        card["decision"] = {"id": "d1", "verdict": "select", "option_id": "yes", "text": "Yes", "by": "anonymous",
                            "ts": "2026-11-10T01:00:00Z", "delivery_id": "x"}
        card.update(flagged_for_session=True, flagged_at="2026-11-10T01:00:00Z")
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [card]}, "archived": {}}))
    first = _reviewer_post(httpd, "/api/comments/q/reply", {"text": "Same words"})
    again = _reviewer_post(httpd, "/api/comments/q/reply", {"text": "  Same words "})
    assert first[0] == again[0] == 200 and again[1] == first[1]
    (stored,) = _stored(directory)
    assert [r["text"] for r in stored["replies"]] == ["Same words"]
    if answered:
        assert stored["decision"]["via"] == "reply" and stored["decision"]["text"] == "Same words"
    assert _reviewer_post(httpd, "/api/rounds/submit", {})[1]["comment_ids"] == ["q"]
    _reviewer_post(httpd, "/api/comments/q/reply", {"text": "Same words"})  # sent: a new reply
    assert [r["text"] for r in _stored(directory)[0]["replies"]] == ["Same words", "Same words"]


def test_the_same_unsent_general_feedback_again_is_that_comment(round_server):
    directory, httpd = round_server
    body = {"anchor_id": "general:v1", "anchor_label": "General feedback", "text": "Overall fine", "version": "v1"}
    assert _reviewer_post(httpd, "/api/comments", body)[0] == _reviewer_post(httpd, "/api/comments", body)[0] == 201
    (stored,) = _stored(directory, "general:v1")
    assert _reviewer_post(httpd, "/api/push-session", {})[1]["comment_ids"] == [stored["id"]]
    _reviewer_post(httpd, "/api/comments", body)  # sent: a new comment
    _reviewer_post(httpd, "/api/comments", {**body, "text": "Other"})
    assert len(_stored(directory, "general:v1")) == 3


def test_words_on_a_withdrawn_question_are_a_note(round_server):
    directory, httpd = round_server
    card = dict(_card(), id="q", version="v1", author="agent:test", status="open", withdrawn=True)
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [card]}, "archived": {}}))
    status, out = _reviewer_post(httpd, "/api/comments/q/decision", {"verdict": "comment", "text": "Late words"})
    (stored,) = _stored(directory)
    assert status == 200 and not stored.get("decision"), stored.get("decision")
    assert [(r["text"], r["sent_at"]) for r in stored["replies"]] == [("Late words", None)]
    assert _reviewer_post(httpd, "/api/push-session", {})[1]["comment_ids"] == ["q"]


def test_words_on_a_withdrawn_question_replace_its_unsent_choice(round_server):
    directory, httpd = round_server
    card = dict(_card(), id="q", version="v1", author="agent:test", status="open")
    sync_server._withdraw_decision(card, "not asked again", "agent:test")
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [card]}, "archived": {}}))
    _reviewer_post(httpd, "/api/comments/q/decision", {"verdict": "accept"})
    _reviewer_post(httpd, "/api/comments/q/decision", {"verdict": "comment", "text": "Not yet"})
    (stored,) = _stored(directory)
    assert (stored["decision"]["verdict"], stored["decision"]["text"]) == ("comment", "Not yet")
    assert [h["verdict"] for h in stored["decision_history"]] == ["accept"]
    assert _reviewer_post(httpd, "/api/rounds/submit", {})[1]["comment_ids"] == ["q"]


# em5q repair 3, D3: words on a withdrawn question posted again are that note, by either route.
@pytest.mark.parametrize("routes", [("decision", "decision"), ("decision", "reply"), ("reply", "decision")])
def test_the_same_words_on_a_withdrawn_question_are_one_note(round_server, routes):
    directory, httpd = round_server
    card = dict(_card(), id="q", version="v1", author="agent:test", status="open")
    sync_server._withdraw_decision(card, "not asked again", "agent:test")
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [card]}, "archived": {}}))
    post = {"decision": lambda: _reviewer_post(httpd, "/api/comments/q/decision", {"verdict": "comment", "text": "Late words"}),
            "reply": lambda: _reviewer_post(httpd, "/api/comments/q/reply", {"text": "Late words"})}
    first, again = post[routes[0]](), post[routes[1]]()
    assert first[0] == again[0] == 200, (first, again)
    (stored,) = _stored(directory)
    assert [(r["text"], r["sent_at"]) for r in stored["replies"]] == [("Late words", None)] and not stored.get("decision")
    assert _reviewer_post(httpd, "/api/push-session", {})[1]["comment_ids"] == ["q"]
    post["decision"]()  # sent: the same words are a new note
    assert [r["text"] for r in _stored(directory)[0]["replies"]] == ["Late words", "Late words"]


# em5q repair 3, H4: a line for a card the server held back is never stored as sent; an older page's lines stay.
@pytest.mark.parametrize("ids", [True, False, "only-held"], ids=["with-ids", "older-page", "only-held"])
def test_held_words_never_reach_the_rounds_history(round_server, ids):
    directory, httpd = round_server
    old = dict(_card(), id="old", version="v1", author="agent:test", status="archived")
    new = _copy("new", "2026-11-10T01:00:00Z", "comment", "Held words", origin_id="old")
    other = _copy("other", "2026-11-10T01:00:00Z", "comment", "Other words", number=2)
    (directory / "comments.json").write_text(json.dumps(
        {"schema_version": 2, "anchors": {"d:q1": [new], "d:q2": [other]}, "archived": {"d:q1": [old]}}))
    lines = [{"cat": "review", "label": "#1 · Ship?", "answer": "Held words", "id": "new"},
             {"cat": "review", "label": "#2 · Ship?", "answer": "Other words", "id": "other"}]
    if not ids:
        lines = [{k: v for k, v in line.items() if k != "id"} for line in lines]
    if ids == "only-held":  # f53p: the card that went without a line gets one
        lines = lines[:1]
    status, sent = _reviewer_post(httpd, "/api/rounds/submit", {"held": ["old"], "send_id": "send-0001", "receipt": lines})
    assert status == 200 and sent["comment_ids"] == ["other"], sent
    status, history = _http(httpd, "GET", "/api/history")
    (round_,) = [r for r in history["rounds"] if r.get("send_id") == "send-0001"]
    answers = [line["answer"] for line in round_["receipt"]]
    assert answers == {True: ["Other words"], False: ["Held words", "Other words"], "only-held": ["Other words"]}[ids], round_["receipt"]
    assert [a["comment_id"] for a in round_["answers"]] == ["other"]
    assert all("id" not in line for line in round_["receipt"])
    (saved,) = [json.loads(x) for x in (directory / "rounds.ndjson").read_text().splitlines()]
    assert all("id" not in line for line in saved["receipt"]) and [a["comment_id"] for a in saved["answers"]] == ["other"]


# em5q repair 3c: a line's id is compared whole with the held ids and dropped; it is never cleaned or refused.
def _saved_lines(directory):
    return json.loads((directory / "rounds.ndjson").read_text().splitlines()[-1]).get("receipt")


def _line(cid, words):
    return {"cat": "review", "label": "#1 · Ship?", "answer": words, "id": cid}


def _with_notes(*cards):  # what a push sends: notes on open cards
    for c in cards:
        c.pop("decision")
        c["replies"] = [{"author": "anonymous", "ts": "2026-11-10T01:00:00Z", "text": "A note", "sent_at": None}]


@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/push-session"])
def test_a_held_copy_with_a_long_id_keeps_its_words_out(round_server, send):
    directory, httpd = round_server
    long = "n" * 201
    old = dict(_card(), id="old", version="v1", author="agent:test", status="archived")
    new = _copy(long, "2026-11-10T01:00:00Z", "comment", "Held words", origin_id="old")
    other = _copy("other", "2026-11-10T01:00:00Z", "comment", "Other words", number=2)
    if send == "/api/push-session":
        _with_notes(new, other)
    (directory / "comments.json").write_text(json.dumps(
        {"schema_version": 2, "anchors": {"d:q1": [new], "d:q2": [other]}, "archived": {"d:q1": [old]}}))
    status, sent = _reviewer_post(httpd, send, {"held": ["old"], "send_id": "send-0001",
                                                "receipt": [_line(long, "Held words"), _line("other", "Other words")]})
    assert status == 200 and sent["comment_ids"] == ["other"] and long in sent["held_ids"], sent
    # Review 15: History lists what went, whatever the summary's line said.
    assert [line["answer"] for line in _saved_lines(directory)] == ["A note" if send == "/api/push-session" else "Other words"]


@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/push-session"])
@pytest.mark.parametrize("case", ["the older note was deleted elsewhere", "both are sent", "words of the older one went to its new copy", "a draft on the older one joined the newer note"])
def test_two_versions_of_a_question_never_share_one_sent_note(round_server, case, send):
    """Review 17: the line of an old copy may only take what no line of the very card has taken."""
    directory, httpd = round_server
    old = _copy("old", "2026-11-10T01:00:00Z", "comment", "")
    new = _copy("new", "2026-11-10T01:00:00Z", "comment", "", origin_id="old")
    _with_notes(old, new)
    old["replies"][0]["text"], new["replies"][0]["text"] = "Older note", "Newer note"
    if case != "both are sent":
        old["replies"] = []
    if case.startswith("a draft"):  # feedbackTarget: the page posts it to the newest copy
        new["replies"].append({**new["replies"][0], "text": "Draft words"})
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [old, new]}, "archived": {}}))
    lines = [_line("old", "Older note"), _line("new", "Newer note")]
    if case.startswith("words"):
        lines = [_line("old", "Newer note")]
    if case.startswith("a draft"):
        lines[0]["answer"] = "Draft words"
    status, sent = _reviewer_post(httpd, send, {"send_id": "send-0001", "receipt": lines})
    went, listed, unlisted = {"the older note was deleted elsewhere": (["new"], ["Newer note"], ["old"]),
                              "both are sent": (["old", "new"], ["Older note", "Newer note"], []),
                              "words of the older one went to its new copy": (["new"], ["Newer note"], []),
                              "a draft on the older one joined the newer note": (["new"], ["Newer note\n\nDraft words"], [])}[case]
    # Review 18: the round has something of this question, so nothing of it is called gone.
    assert status == 200 and (sent["comment_ids"], sent["gone_ids"], sent["unlisted_ids"]) == (went, [], unlisted), sent
    assert [line["answer"] for line in _saved_lines(directory)] == listed


@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/push-session"])
def test_a_comment_deleted_elsewhere_does_not_stand_in_history(round_server, send):
    directory, httpd = round_server
    kept = {"id": "kept", "anchor_id": "d:q1", "version": "v1", "number": 2, "text": "Kept", "author": "anonymous",
            "created_at": "2026-11-10T01:00:00Z", "status": "open", "replies": []}
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [kept]}, "archived": {}}))
    status, sent = _reviewer_post(httpd, send, {"send_id": "send-0001", "receipt": [
        _line("deleted", "Deleted"), _line("kept", "Kept"), _line("gf:review", "General"), _line("pending-1x", "Still being saved at the press")]})
    assert status == 200 and (sent["comment_ids"], sent["gone_ids"]) == (["kept"], ["deleted"]), sent
    assert [line["answer"] for line in _saved_lines(directory)] == ["Kept", "General", "Still being saved at the press"]


@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/push-session"])
def test_words_that_begin_like_a_label_stand_in_history_as_they_are(round_server, send):
    directory, httpd = round_server
    words = "Comment: my own word"
    card = _copy("own", "2026-11-10T01:00:00Z", "comment", words)
    if send == "/api/push-session":
        _with_notes(card)
        card["replies"][0]["text"] = words
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [card]}, "archived": {}}))
    assert _reviewer_post(httpd, send, {"send_id": "send-0001", "receipt": [_line("own", words)]})[0] == 200
    assert [line["answer"] for line in _saved_lines(directory)] == [words]


def test_ids_that_share_their_first_200_characters_are_different_cards(round_server):
    directory, httpd = round_server
    held, kept = "x" * 200, "x" * 200 + "b"
    cards = [_copy(held, "2026-11-10T01:00:00Z", "comment", "Held words"),
             _copy(kept, "2026-11-10T01:00:00Z", "comment", "Kept words", number=2)]
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": cards[:1], "d:q2": cards[1:]}, "archived": {}}))
    status, sent = _reviewer_post(httpd, "/api/rounds/submit", {"held": [held], "send_id": "send-0001",
                                                                "receipt": [_line(held, "Held words"), _line(kept, "Kept words")]})
    assert status == 200 and sent["comment_ids"] == [kept], sent
    assert [line["answer"] for line in _saved_lines(directory)] == ["Kept words"]


@pytest.mark.parametrize("cid", ["other\u0001", "", 5, None], ids=["control-character", "empty", "number", "null"])
def test_an_odd_line_id_never_stops_the_send_and_no_id_is_stored(round_server, cid):
    directory, httpd = round_server
    other = _copy("other", "2026-11-10T01:00:00Z", "comment", "Other words", number=2)
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q2": [other]}, "archived": {}}))
    status, sent = _reviewer_post(httpd, "/api/rounds/submit", {"send_id": "send-0001", "receipt": [_line(cid, "Other words")]})
    assert status == 200 and sent["comment_ids"] == ["other"], sent
    # A line that names a card this page does not have (any more) is not listed as sent (review 17); the card that went is (f53p).
    assert _saved_lines(directory) == [{"cat": "review", "label": "#2 · Ship?" if cid == "other\u0001" else "#1 · Ship?", "answer": "Other words"}]


@pytest.mark.parametrize("send", ["/api/rounds/submit", "/api/push-session"])
def test_every_card_that_goes_has_one_line(round_server, send):
    """agent-annotate-f53p: the tab may not have read yet what was saved elsewhere."""
    directory, httpd = round_server
    asked = [_copy(f"card{n}", "2026-11-10T01:00:00Z", "comment", f"Words {n}", number=n) for n in (1, 2, 3)]
    if send == "/api/push-session":
        _with_notes(*asked)
        for n, card in enumerate(asked, 1):
            card["replies"][0]["text"] = f"Words {n}"
    asked[1].update(category="findings", finding={"set": "design", "title": "The gap"})
    asked[2].update(category="plans", doc="plan:p1")
    said = {"version": "v1", "author": "anonymous", "created_at": "2026-11-10T01:00:00Z", "status": "open", "replies": []}
    general = [dict(said, id=f"g{n}", anchor_id="general:v1", number=9 + n, text=text) for n, text in enumerate(("Mine", "From elsewhere"))]
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {**{f"d:q{n}": [c] for n, c in enumerate(asked, 1)}, "general:v1": general}, "archived": {}}))
    assert _reviewer_post(httpd, send, {"send_id": "send-0001", "receipt": [_line("card1", "Words 1"),
        {"cat": "review", "label": "General feedback", "answer": "Mine", "id": "gf:review"}]})[0] == 200
    assert _saved_lines(directory) == [
        {"cat": "review", "label": "#1 · Ship?", "answer": "Words 1"},
        {"cat": "review", "label": "General feedback", "answer": "Mine"},
        {"cat": "findings", "label": "#2 · The gap", "answer": "Words 2"},
        {"cat": "plans", "label": "#3 · Ship?", "answer": "Words 3", "doc": "plan:p1"},
        {"cat": "review", "label": "#10 · General feedback", "answer": "From elsewhere"}]


def test_the_server_says_its_lines_may_name_their_card(round_server):
    assert _http(round_server[1], "GET", "/api/capabilities")[1]["receipt_ids"] is True


def test_a_carried_accept_moves_the_accepted_state(round_server, tmp_path):
    prior = _copy("prior", "2026-11-10T01:00:00Z", "accept", None, status="user_confirmed")
    old, fresh = _publish_over(round_server, tmp_path, prior)
    assert (fresh["decision"]["verdict"], fresh["status"]) == ("accept", "user_confirmed")
    assert old["status"] != "user_confirmed" and not old.get("decision"), old


def test_a_choice_stays_when_another_reviewers_note_would_be_stuck(round_server, tmp_path):
    prior = _copy("prior", "2026-11-10T01:00:00Z", "select", "Yes", "yes",
                  replies=[{"author": "other@example.com", "ts": "2026-11-10T01:00:00Z", "text": "Mine", "sent_at": None}])
    old, fresh = _publish_over(round_server, tmp_path, prior)
    assert old["decision"]["option_id"] == "yes" and old["decision"]["round_pending"]
    assert not fresh.get("decision")


def test_two_choices_in_one_second_both_stay_stored(round_server, tmp_path):
    directory, httpd = round_server
    first = _copy("first", "2026-11-10T01:00:00Z", "select", "Yes", "yes")
    second = _copy("second", "2026-11-10T01:00:00Z", "select", "No", "no", origin_id="first")
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [first, second]}, "archived": {}}))
    _, draft = _stage_round(directory, tmp_path)
    assert _ready(httpd, draft, [_card()])[0] == 200
    cards = _stored(directory)
    answers = sorted((c.get("decision") or {}).get("option_id") or "" for c in cards)
    assert answers == ["", "no", "yes"], [c.get("decision") for c in cards]


def test_the_server_says_it_understands_held(round_server):
    assert _http(round_server[1], "GET", "/api/capabilities")[1]["held"] is True


def test_server_card_failure_keeps_previous_round_and_store(round_server, tmp_path):
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path, cards=[_card(), _card(2)])
    before = (directory / 'comments.json').read_bytes()
    broken = _card(2)
    broken['decision_request']['evidence'] = [{'anchor': 's:missing', 'label': 'Missing'}]
    assert _ready(httpd, draft, [_card(), broken])[0] == 400
    assert cli._read_meta(directory)['current'] == 'v1'
    assert (directory / 'comments.json').read_bytes() == before
    assert _http(httpd, 'GET', '/content?v=v2')[0] == 404
    assert _http(httpd, 'GET', '/versions/v2.html')[0] == 404
    (directory / 'content').mkdir()
    assert _http(httpd, 'GET', '/?v=v2')[0] == 404
    assert _http(httpd, 'GET', '/current.meta.json')[1]['history'] == [{'version': 'v1', 'label': 'Old'}]


def test_number_conflict_keeps_previous_round(round_server, tmp_path):
    directory, httpd = round_server
    _http(httpd, 'POST', '/api/comments', {'anchor_id': 's:old', 'text': 'Existing', 'number': 1})
    _, draft = _stage_round(directory, tmp_path)
    before = (directory / 'comments.json').read_bytes()
    assert _ready(httpd, draft, [_card()])[0] == 409
    assert (directory / 'comments.json').read_bytes() == before
    assert cli._read_meta(directory)['current'] == 'v1'


def test_checked_draft_cannot_change_before_commit(round_server, tmp_path):
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path)
    with (directory / 'versions/v2.html').open('a') as stream:
        stream.write('Changed after checking')
    assert _ready(httpd, draft, [])[0] == 409
    assert cli._read_meta(directory)['current'] == 'v1'


def test_unchecked_draft_cannot_be_committed(round_server, tmp_path):
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path)
    draft.pop('verified')
    sync_server._atomic_write_json(directory / '.review-drafts/v2.json', draft)
    assert _ready(httpd, draft, [])[0] == 409
    assert cli._read_meta(directory)['current'] == 'v1'


def test_generated_shown_page_cannot_be_rewritten(tmp_path):
    directory = _page(tmp_path)
    source = tmp_path / 'page.md'
    source.write_text('---\ntitle: Changed\n---\n\n## Changed\n\nOops.\n')
    before = (directory / 'versions/v1.html').read_bytes()
    with pytest.raises(pagegen.PageGenError, match='immutable; use v2'):
        pagegen.generate(source, directory, 'v1')
    assert (directory / 'versions/v1.html').read_bytes() == before


def test_a_ready_round_rejects_later_card_authoring(round_server, tmp_path, monkeypatch, capsys):
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path)
    assert _ready(httpd, draft, [_card()])[0] == 200
    before = (directory / 'comments.json').read_bytes()
    assert _http(httpd, 'POST', '/api/comments/batch', {'items': [_card()]})[0] == 409
    card = _http(httpd, 'GET', '/comments.json')[1]['anchors']['d:q1'][0]
    assert _http(httpd, 'PUT', '/api/comments/' + card['id'], {'text': 'Changed'})[0] == 409
    record = {'slug_dir': str(directory), 'port': httpd.server_port}
    monkeypatch.setattr(cli, '_resolve_scoped_slug', lambda *a: ('test', 'review', record))
    source = tmp_path / 'cards.json'
    source.write_text(json.dumps([_card()]))
    assert cli.cmd_ask(argparse.Namespace(slug='review', project='test', from_file=str(source),
        version='v2', author='agent:test', json=False)) == 2
    assert 'immutable; use v3' in capsys.readouterr().err
    assert (directory / 'comments.json').read_bytes() == before


@pytest.mark.parametrize("current_link", [True, False])
def test_a_failed_commit_rolls_back_the_cards_and_metadata(round_server, tmp_path, monkeypatch, current_link):
    from agent_annotate import review_versions
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path)
    if not current_link:
        current = directory / 'current.html'
        data = current.read_bytes()
        current.unlink()
        current.write_bytes(data)
    before = {name: (directory / name).read_bytes() for name in ('comments.json', 'current.meta.json', 'current.html')}
    def fail(*args):
        raise OSError('simulated metadata write failure')
    monkeypatch.setattr(review_versions, 'activate', fail)
    assert _ready(httpd, draft, [_card()])[0] == 500
    assert all((directory / name).read_bytes() == data for name, data in before.items())
    assert (directory / 'current.html').is_symlink() is current_link
    assert _http(httpd, 'GET', '/content?v=v2')[0] == 404


def test_a_round_cannot_omit_staged_cards(round_server, tmp_path):
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path)
    assert _ready(httpd, draft, [])[0] == 400
    assert cli._read_meta(directory)['current'] == 'v1'


def test_fix_option_is_available_on_the_one_command_path():
    args = cli.build_parser().parse_args(['new', '/tmp/draft', '--from', '/tmp/page.md',
        '--version', 'v2', '--publish', '--ask', '--fixes', 'v1'])
    assert args.fixes == 'v1' and args.publish and args.ask


def test_old_servers_are_refused_before_any_card_is_posted(round_server, tmp_path, monkeypatch, capsys):
    directory, _ = round_server
    _stage_round(directory, tmp_path)
    calls = []
    def api(record, method, path, body, author):
        calls.append((method, path))
        return 200, {'batch': True}
    monkeypatch.setattr(cli, '_api', api)
    assert cli._commit_review({'slug_dir': str(directory)}, 'v2', [_card()], 'agent:test') == 2
    assert calls == [('GET', '/api/capabilities')]
    assert 'no cards were posted' in capsys.readouterr().err
    assert cli._read_meta(directory)['current'] == 'v1'


def test_unpublished_review_items_are_hidden_from_api_and_badge_counts(round_server, tmp_path):
    directory, httpd = round_server
    _stage_round(directory, tmp_path)
    old = {**_card(9), 'id': 'old', 'version': 'v1', 'author': 'agent:test', 'status': 'open'}
    staged = {**_card(), 'id': 'staged', 'author': 'agent:test', 'status': 'open'}
    store = {'schema_version': 2, 'anchors': {'d:q9': [old], 'd:q1': [staged]}, 'archived': {}}
    (directory / 'comments.json').write_text(json.dumps(store))
    before = (directory / 'comments.json').read_bytes()
    for route in ('/comments.json', '/comments.json?view=poll'):
        body = _http(httpd, 'GET', route)[1]
        assert [c['id'] for items in body['anchors'].values() for c in items] == ['old']
    assert [c['id'] for c in _http(httpd, 'GET', '/api/comments')[1]] == ['old']
    categories = _http(httpd, 'GET', '/api/categories')[1]['categories']
    assert next(c for c in categories if c['id'] == 'review')['counts']['needs_you'] == 1
    assert (directory / 'comments.json').read_bytes() == before
    from agent_annotate.review_versions import activate
    activate(directory, 'v2')
    body = _http(httpd, 'GET', '/comments.json?view=poll')[1]
    assert {c['id'] for items in body['anchors'].values() for c in items} == {'old', 'staged'}


def test_an_interrupted_initial_round_is_hidden_without_published_metadata(tmp_path):
    from agent_annotate.review_versions import stage, visible_store
    stage(tmp_path, 'v1', 'Initial', None, {})
    item = {**_card(), 'version': 'v1'}
    plan = {**item, 'category': 'plans', 'doc': 'plan:rollout'}
    store = {'anchors': {'draft': [item], 'plan': [plan]}, 'archived': {}}
    result = visible_store(tmp_path, store, {})
    assert result['anchors']['draft'] == []
    assert result['anchors']['plan'] == [plan]
    assert store['anchors']['draft'] == [item]


def test_initial_page_root_waits_until_a_version_is_ready(round_server, tmp_path):
    directory, httpd = round_server
    (directory / 'current.html').unlink()
    (directory / 'current.meta.json').write_text('{}')
    _, draft = _stage_round(directory, tmp_path)
    (directory / 'content').mkdir()
    assert _http(httpd, 'GET', '/')[0] == 503
    assert _http(httpd, 'GET', '/?v=v2')[0] == 404
    assert _http(httpd, 'GET', '/__review_preview/v2/' + draft['preview'] + '/')[0] == 200


def test_completed_metadata_wins_over_a_leftover_draft_marker(round_server, tmp_path):
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path)
    assert _ready(httpd, draft, [_card()])[0] == 200
    sync_server._atomic_write_json(directory / '.review-drafts/v2.json', draft)
    assert _http(httpd, 'GET', '/?v=v2')[0] == 200
    assert _http(httpd, 'GET', '/content?v=v2')[0] == 200
    assert _http(httpd, 'GET', '/versions/v2.html')[0] == 200
    assert _http(httpd, 'GET', '/__review_preview/v2/' + draft['preview'] + '/')[0] == 404


def test_checks_cannot_recreate_a_draft_after_a_peer_has_published(round_server, tmp_path, monkeypatch):
    from agent_annotate.review_versions import draft_path
    from agent_annotate.verify import PASS, StageResult, VerifyReport
    directory, httpd = round_server
    _, draft = _stage_round(directory, tmp_path)
    def check(*args, **kwargs):
        assert _ready(httpd, draft, [_card()])[0] == 200
        return VerifyReport([StageResult('origin', 'http://localhost/', PASS, 'ok')])
    monkeypatch.setattr(cli, '_verify_published', check)
    with pytest.raises(ValueError, match='immutable; use v3'):
        cli._run_gate({'slug_dir': str(directory), 'port': httpd.server_port},
            argparse.Namespace(candidate_version='v2', verify_timeout=1))
    assert not draft_path(directory, 'v2').exists()
    assert _http(httpd, 'GET', '/content?v=v2')[0] == 200


def test_a_later_draft_cannot_replace_the_cards_of_the_round_being_published(tmp_path):
    directory = _page(tmp_path)
    first, _ = _stage_round(directory, tmp_path)
    source = tmp_path / 'later.md'
    later = _card()
    later['text'] = later['decision_request']['prompt'] = 'A later question?'
    source.write_text('---\ntitle: Later\n---\n\n## Evidence\n\nReady.\n\n```cards\n' + json.dumps([later]) + '\n```\n')
    pagegen.generate(source, directory, 'v3')
    assert json.loads(first['cards_json'].read_text())[0]['decision_request']['prompt'] == 'Ship?'
    assert json.loads((directory / 'cards.json').read_text())[0]['decision_request']['prompt'] == 'A later question?'


# #40100: a new answer on one copy of a question; the reviewer's unsent answer on another copy gives way.
def _pick(httpd, cid, option):
    status, _ = _reviewer_post(httpd, f"/api/comments/{cid}/decision",
                               {"verdict": "select", "option_id": option, "text": option.title()})
    assert status == 200


def _unsent(directory):
    return [(c["id"], c["decision"]["text"]) for c in _stored(directory) if (c.get("decision") or {}).get("round_pending")]


def _went(directory):
    return [(a["comment_id"], a["text"]) for line in (directory / "rounds.ndjson").read_text().splitlines()
            for a in json.loads(line)["answers"]]


def _answered_then_published(round_server, tmp_path, before, prompt=None, **prior):
    """Question 1 on v1, `before(httpd)` works on it as "prior", then v2 asks it again (`prompt`: changed); returns v2's id."""
    directory, httpd = round_server
    card = {**_card(), "id": "prior", "version": "v1", "author": "agent:test", "status": "open", **prior}
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [card]}, "archived": {}}))
    before(httpd)
    again = _card()
    if prompt:
        again["decision_request"]["prompt"] = prompt
    _, draft = _stage_round(directory, tmp_path, cards=[again])
    assert _ready(httpd, draft, [again])[0] == 200
    return _stored(directory)[1]["id"]


@pytest.mark.parametrize("words", [False, True], ids=["choice", "words"])
def test_a_new_answer_on_the_open_copy_replaces_the_carried_one(round_server, tmp_path, words):
    directory, httpd = round_server
    new = _answered_then_published(round_server, tmp_path, lambda httpd: _pick(httpd, "prior", "yes"))
    assert _unsent(directory) == [(new, "Yes")]
    _reviewer_post(httpd, "/api/comments/prior/decision",
                   {"verdict": "comment", "text": "Not before QA"} if words else {"verdict": "select", "option_id": "no", "text": "No"})
    want = "Not before QA" if words else "No"
    assert _unsent(directory) == [("prior", want)]  # also when both were saved in the same second
    copy = _stored(directory)[1]
    assert copy["status"] == "open" and [h["text"] for h in copy["decision_history"]] == ["Yes"]
    assert _reviewer_post(httpd, "/api/rounds/submit")[1]["comment_ids"] == ["prior"]
    assert _went(directory) == [("prior", want)]
    assert [c["decision"]["text"] for c in _stored(directory)] == [want, want]


def test_a_new_answer_on_the_newer_copy_replaces_the_late_one_on_the_older(round_server, tmp_path):
    directory, httpd = round_server
    new = _answered_then_published(round_server, tmp_path, lambda httpd: None)
    _pick(httpd, "prior", "yes")
    _pick(httpd, new, "no")
    old = _stored(directory)[0]
    assert _unsent(directory) == [(new, "No")] and (old["status"], old["response_text"]) == ("addressed_by_agent", "Asked again in v2.")
    _reviewer_post(httpd, "/api/rounds/submit")
    assert _went(directory) == [(new, "No")]


def test_a_sent_answer_comes_back_on_the_copy_that_gives_its_change_up(round_server, tmp_path):
    directory, httpd = round_server
    def answered(httpd):
        _pick(httpd, "prior", "yes")
        _reviewer_post(httpd, "/api/rounds/submit")
    new = _answered_then_published(round_server, tmp_path, answered)
    _pick(httpd, new, "no")
    _reviewer_post(httpd, "/api/comments/prior/decision", {"verdict": "comment", "text": "Not before QA"})
    copy = _stored(directory)[1]
    assert _unsent(directory) == [("prior", "Not before QA")]
    assert copy["decision"]["text"] == "Yes" and [h["text"] for h in copy["decision_history"]] == ["No"]
    _reviewer_post(httpd, "/api/rounds/submit")
    assert _went(directory) == [("prior", "Yes"), ("prior", "Not before QA")]
    assert [c["decision"]["text"] for c in _stored(directory)] == ["Not before QA"] * 2


def test_an_answer_to_a_changed_question_stays(round_server, tmp_path):
    directory, httpd = round_server
    new = _answered_then_published(round_server, tmp_path, lambda httpd: None, prompt="Ship to production?")
    _pick(httpd, new, "yes")
    _pick(httpd, "prior", "no")
    assert _unsent(directory) == [("prior", "No"), (new, "Yes")]


def test_words_the_publication_took_to_a_changed_question_give_way_where_they_were_given(round_server, tmp_path):
    directory, httpd = round_server
    def first(httpd):
        _reviewer_post(httpd, "/api/comments/prior/decision", {"verdict": "comment", "text": "First words"})
    new = _answered_then_published(round_server, tmp_path, first, prompt="Ship to production?")
    assert _unsent(directory) == [(new, "First words")]
    _reviewer_post(httpd, "/api/comments/prior/decision", {"verdict": "comment", "text": "Second words"})
    assert _unsent(directory) == [("prior", "Second words")]


def test_a_copy_the_agent_resolved_keeps_its_explanation(round_server, tmp_path):
    directory, httpd = round_server
    new = _answered_then_published(round_server, tmp_path, lambda httpd: _pick(httpd, "prior", "yes"))
    store = json.loads((directory / "comments.json").read_text())
    store["anchors"]["d:q1"][1].update(status="addressed_by_agent", response_text="Shipped in build 12.")
    sync_server._atomic_write_json(directory / "comments.json", store)
    _pick(httpd, "prior", "no")
    copy = _stored(directory)[1]
    assert copy["id"] == new and (copy["status"], copy["response_text"]) == ("addressed_by_agent", "Shipped in build 12.")
    _reviewer_post(httpd, "/api/rounds/submit")
    assert _went(directory) == [("prior", "No")]


@pytest.mark.parametrize("on", ["older", "newer"])
def test_a_follow_up_note_stays_on_its_copy_and_goes_once(round_server, tmp_path, on):
    directory, httpd = round_server
    def answered(httpd):
        _pick(httpd, "prior", "yes")
        _reviewer_post(httpd, "/api/rounds/submit")
    new = _answered_then_published(round_server, tmp_path, answered)
    noted, other = ("prior", new) if on == "older" else (new, "prior")
    _reviewer_post(httpd, f"/api/comments/{noted}/reply", {"text": "Follow-up"})
    before = {c["id"]: c["replies"] for c in _stored(directory)}
    _pick(httpd, other, "no")
    now = {c["id"]: c["replies"] for c in _stored(directory)}
    assert now[noted] == before[noted] and "Follow-up" not in json.dumps(now[other])
    _reviewer_post(httpd, "/api/rounds/submit")
    assert sorted(_went(directory)[1:]) == sorted([(other, "No"), (noted, "Follow-up")])


def test_a_note_on_the_open_copy_never_drops_the_choice_carried_from_it(round_server, tmp_path):
    # The open v1 page still shows the choice, so this is a note to it; the store makes it v1's answer in words.
    directory, httpd = round_server
    new = _answered_then_published(round_server, tmp_path, lambda httpd: _pick(httpd, "prior", "yes"))
    _reviewer_post(httpd, "/api/comments/prior/reply", {"text": "One more thing"})
    _reviewer_post(httpd, "/api/rounds/submit")
    assert sorted(_went(directory)) == sorted([(new, "Yes"), ("prior", "One more thing")])


def test_a_typed_note_that_reads_like_an_automatic_message_stays(round_server, tmp_path):
    directory, httpd = round_server
    new = _answered_then_published(round_server, tmp_path, lambda httpd: _pick(httpd, "prior", "yes"))
    _reviewer_post(httpd, f"/api/comments/{new}/reply", {"text": "✓ Accepted by QA"})
    _pick(httpd, "prior", "no")
    assert _unsent(directory) == [("prior", "No")]
    assert [r["text"] for r in _stored(directory)[1]["replies"]] == ["✓ Accepted by QA"]


def test_a_copy_that_was_changed_before_it_gives_up_sends_nothing(round_server, tmp_path):
    directory, httpd = round_server
    new = _answered_then_published(round_server, tmp_path, lambda httpd: _pick(httpd, "prior", "yes"))
    _pick(httpd, new, "no")
    _reviewer_post(httpd, "/api/comments/prior/decision", {"verdict": "comment", "text": "Not before QA"})
    assert _reviewer_post(httpd, "/api/rounds/submit")[1]["comment_ids"] == ["prior"]
    assert _went(directory) == [("prior", "Not before QA")]


@pytest.mark.parametrize("odd", [{"replies": 42}, {"replies": {"k": "note"}}, {"decision_history": 42}, {"decision_history": "old"}],
                         ids=["replies-number", "replies-map", "history-number", "history-text"])
def test_an_unsent_answer_on_an_oddly_stored_copy_is_left_alone(round_server, odd):
    directory, httpd = round_server
    old = _copy("old", "2026-11-10T01:00:00Z", "select", "Yes", "yes", **odd)
    new = {**_copy("new", "2026-11-10T01:00:00Z", "select", "Yes", "yes", version="v2", origin_id="old"), "decision": None}
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [old, new]}, "archived": {}}))
    _pick(httpd, "new", "no")
    assert _stored(directory)[0] == old and _stored(directory)[1]["decision"]["text"] == "No"


def test_another_reviewers_unsent_answer_stays_on_its_copy():
    theirs, mine = (_copy(cid, "2026-11-10T01:00:00Z", "select", "Yes", "yes", **extra) for cid, extra in (("old", {}), ("new", {"origin_id": "old"})))
    store = {"anchors": {"d:q1": [theirs, mine]}, "archived": {}}
    before = json.dumps(theirs)
    sync_server._give_up_unsent(store, mine, {"someone@example.com"}, {"v1": 0, "v2": 1})
    assert json.dumps(theirs) == before


@pytest.mark.parametrize("odd", [{"decision": "accept"}, {"decision": None, "replies": None}, {"replies": ["hi"]}, {"replies": "hi"}])
def test_an_oddly_stored_copy_never_stops_an_answer_or_a_send(round_server, odd):
    directory, httpd = round_server
    card = dict(_card(), id="new", version="v2", origin_id="old", author="agent:test", status="open")
    (directory / "comments.json").write_text(json.dumps(
        {"schema_version": 2, "anchors": {"d:q1": [{**card, "id": "old", "version": "v1", **odd}, card]}, "archived": {}}))
    _pick(httpd, "new", "yes")
    assert _reviewer_post(httpd, "/api/rounds/submit")[1]["comment_ids"] == ["new"]
    assert _stored(directory)[0].get("decision") == odd.get("decision")


def _timed(call):
    started = time.monotonic()
    got = call()
    return time.monotonic() - started, got


@pytest.mark.parametrize("split", [False, True], ids=["one-file", "split"])
def test_a_slow_whole_read_never_holds_up_a_save_a_send_or_a_short_read(round_server, monkeypatch, split):
    # #40118: the whole list (FLD: 49 MB, 75 s on a busy Mac) was built inside the page's one lock, so every save waited.
    from agent_annotate import cold
    if split:
        monkeypatch.setattr(cold, "MIN_ITEMS", 1)
    directory, httpd = round_server
    old = [dict(_card(n), id=f"old-{n}", version="v1", author="agent:test", status="addressed_by_agent") for n in (2, 3)]
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "archived": {},
        "anchors": {"d:q1": [dict(_card(), id="now", version="v1", author="agent:test", status="open"), *old]}}))
    _get(httpd, "/comments.json?view=page")
    building, go, builds, compress = threading.Event(), threading.Event(), [], sync_server.gzip.compress

    def slow(data, *args, **kwargs):
        if b'"anchors"' in data and b'"partial"' not in data:
            builds.append(data)
            if len(builds) == 1:
                building.set()
                go.wait(15)
        return compress(data, *args, **kwargs)
    monkeypatch.setattr(sync_server.gzip, "compress", slow)
    before = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"][0]
    with ThreadPoolExecutor(3) as pool:
        whole = [pool.submit(_get, httpd, "/comments.json?view=poll")]
        try:
            assert building.wait(5)
            whole.append(pool.submit(_get, httpd, "/comments.json?view=poll"))  # a second tab joins the build
            time.sleep(0.2)
            for call in (lambda: _pick(httpd, "now", "yes"), lambda: _get(httpd, "/comments.json?view=page"),
                         lambda: _reviewer_post(httpd, "/api/rounds/submit")):
                took, _ = _timed(call)
                assert took < 1
            assert _went(directory) == [("now", "Yes")]
        finally:
            go.set()
        first, second = (read.result(20) for read in whole)
    assert len(builds) == 1 and first == second
    cards = {c["id"]: c for c in first[1]["anchors"]["d:q1"]}
    assert sorted(cards) == ["now", "old-2", "old-3"]
    assert not cards["now"].get("decision") and cards["now"]["status"] == before["status"]  # one state: before the save
    _, after = _get(httpd, "/comments.json?view=poll")
    assert next(c for c in after["anchors"]["d:q1"] if c["id"] == "now")["decision"]["text"] == "Yes" and len(builds) == 2


def test_a_list_built_before_a_save_and_kept_after_it_is_never_served(round_server):
    # A build ends without the lock: a save, and a reader after it, can come between its check and its entry in the cache.
    directory, httpd = round_server
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "archived": {},
        "anchors": {"d:q1": [dict(_card(), id="now", version="v1", author="agent:test", status="open")]}}))
    _get(httpd, "/comments.json?view=poll")
    cache = httpd.RequestHandlerClass._store_responses
    late = {key: entry for key, entry in cache.items() if key[0] == "poll"}
    assert late
    _pick(httpd, "now", "yes")
    _get(httpd, "/comments.json?view=page")  # the cache now stands for the store after the save
    cache.update(late)
    assert _get(httpd, "/comments.json?view=poll")[1]["anchors"]["d:q1"][0]["decision"]["text"] == "Yes"


def test_a_whole_read_that_fails_to_build_is_built_again(round_server, monkeypatch):
    directory, httpd = round_server
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "archived": {},
        "anchors": {"d:q1": [dict(_card(), id="now", version="v1", author="agent:test", status="open")]}}))
    build, failed = sync_server._store_json, []

    def once(store):
        if not failed:
            failed.append(1)
            raise OSError("build failed")
        return build(store)
    monkeypatch.setattr(sync_server, "_store_json", once)
    with contextlib.suppress(OSError, http.client.HTTPException, ValueError):
        _get(httpd, "/comments.json?view=poll")
    assert failed and not httpd.RequestHandlerClass._store_builds
    assert _get(httpd, "/comments.json?view=poll")[1]["anchors"]["d:q1"][0]["id"] == "now"


def test_the_whole_list_is_written_as_json_dumps_writes_it():
    store = {"schema_version": 2, "anchors": {"d:q1": [{"id": "ä", "n": 1}], "d:none": []}, "archived": {}, "numbers": {"a": 1}, "current_version": None}
    assert sync_server._store_json(store) == json.dumps(store, ensure_ascii=False, separators=(",", ":")).encode()


def _get(httpd, path):
    conn = http.client.HTTPConnection('127.0.0.1', httpd.server_port, timeout=20)
    conn.request('GET', path, headers={"Accept-Encoding": "gzip", "Sec-Fetch-Site": "same-origin"})  # the reviewer's browser
    response = conn.getresponse()
    body = response.read()
    conn.close()
    return response.status, json.loads(gzip.decompress(body) if response.getheader("Content-Encoding") == "gzip" else body)


def _read(httpd, path):
    conn = http.client.HTTPConnection('127.0.0.1', httpd.server_port, timeout=5)
    conn.request('GET', path, headers={"Sec-Fetch-Site": "same-origin"})  # the reviewer's browser
    response = conn.getresponse()
    body = json.loads(response.read())
    conn.close()
    return response.status, response.getheader('ETag'), body


@pytest.mark.parametrize("split", [False, True], ids=["one-file", "split"])
def test_the_short_list_also_brings_the_cards_it_is_asked_for(round_server, monkeypatch, split):
    # #40118: the reviewer's typed text sits on cards view=page leaves out; it must not take the whole list to show it.
    from agent_annotate import cold
    if split:
        monkeypatch.setattr(cold, "MIN_ITEMS", 1)
    directory, httpd = round_server
    old = [dict(_card(n), id=cid, anchor_id="d:q1", version=version, author="agent:test", status="addressed_by_agent")
           for n, cid, version in ((2, "old-2", "v1"), (3, "old-3", "v1"), (4, "old-4", "v1"), (5, "draft", "v9"))]
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "archived": {},
        "anchors": {"d:q1": [dict(_card(), id="now", version="v1", author="agent:test", status="open"), *old]}}))
    meta = json.loads((directory / "current.meta.json").read_text())
    meta["history"].append(dict(meta["history"][-1], version="v2"))
    meta["current"] = "v2"
    (directory / "current.meta.json").write_text(json.dumps(meta))
    def ids(body):
        return sorted(c["id"] for items in body["anchors"].values() for c in items)
    _, plain_tag, plain = _read(httpd, "/comments.json?view=page")
    assert ids(plain) == ["now"] and plain["omitted"]["review"]["earlier"] == 3
    status, tag, more = _read(httpd, "/comments.json?view=page&also=old-3,old-2,now,nobody,draft")
    assert status == 200 and tag != plain_tag
    assert ids(more) == ["now", "old-2", "old-3"]  # an unpublished version's card never comes along
    assert (more["numbers"]["old-2"], more["numbers"]["old-3"]) == (2, 3) and more["partial"]
    assert more["omitted"]["review"]["earlier"] == 1
    _, again, back = _read(httpd, "/comments.json?view=page")
    assert again == plain_tag and ids(back) == ["now"] and back["omitted"] == plain["omitted"]
