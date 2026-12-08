"""`inbox`, `cards` and `ask`: compact output, session-keyed cursors, one
batch call per round.
"""

import http.server
import json
import threading
from types import SimpleNamespace

import pytest

from agent_annotate import cli
from agent_annotate.sync_server import make_handler


def _slug(tmp_path):
    slug_dir = tmp_path / "pages" / "demo"
    slug_dir.mkdir(parents=True)
    (slug_dir / "comments.json").write_text(json.dumps({
        "schema_version": 2,
        "anchors": {
            "s:a": [{"id": "aaaaaaaaaaaa", "anchor_id": "s:a", "text": "Rename status?", "status": "open",
                     "version": "v1", "decision_request": {"prompt": "Rename status?"},
                     "decision": {"verdict": "accept", "text": None, "ts": "2026-09-17T10:00:00Z", "by": "r@x"}}],
            "s:b": [{"id": "bbbbbbbbbbbb", "anchor_id": "s:b", "text": "Drop column?", "status": "open",
                     "version": "v1", "decision_request": {"prompt": "Drop column?"}}],
        },
        "archived": {},
    }))
    (slug_dir / "current.meta.json").write_text(json.dumps({"current": "v1", "history": []}))
    return slug_dir


@pytest.fixture
def registry(tmp_path, monkeypatch):
    slug_dir = _slug(tmp_path)
    bus_dir = tmp_path / "bus" / "proj"
    bus_dir.mkdir(parents=True)
    bus = bus_dir / "demo.ndjson"
    events = [
        {"ts": "2026-09-17T09:00:00Z", "event": "comment_created", "slug": "demo",
         "comment_id": "aaaaaaaaaaaa", "anchor_id": "s:a", "author": "agent:test", "version": "v1"},
        {"ts": "2026-09-17T09:00:01Z", "event": "seen_updated", "slug": "demo", "author": "r@x"},
        {"ts": "2026-09-17T10:00:00Z", "event": "round_submitted", "slug": "demo",
         "comment_id": "aaaaaaaaaaaa", "anchor_id": "s:a", "author": "r@x", "decision": "accept",
         "old_status": "open", "new_status": "user_confirmed"},
    ]
    bus.write_text("".join(json.dumps(e) + "\n" for e in events))
    record = {"slug": "demo", "slug_dir": str(slug_dir), "project": "proj", "pid": 0, "port": 8899,
              "local_url": "http://localhost:8899/", "bus_file": str(bus), "owner_session": "sess-owner"}
    monkeypatch.setattr(cli, "_registry_entries", lambda: [("proj", "demo", record)])
    monkeypatch.setattr(cli, "BUS_OFFSET_ROOT", tmp_path / "state" / "bus-offsets")
    return SimpleNamespace(slug_dir=slug_dir, bus=bus, record=record)


def _inbox(**over):
    base = dict(slug="demo", project=None, unread=False, json=False, all_events=False)
    base.update(over)
    return SimpleNamespace(**base)


def test_inbox_is_one_line_per_item_led_by_its_handle(registry, capsys):
    with registry.bus.open("a") as f:
        f.write(json.dumps({"ts": "2026-09-17T10:05:00Z", "event": "version_published", "version": "v2"}) + "\n")
    assert cli.cmd_inbox(_inbox()) == 0
    assert capsys.readouterr().out.splitlines() == [
        "#1 created Rename status?",
        "#1 round_submitted accept Rename status?",
        "1 card unanswered",
        f"resolve when done: {cli._inv()} resolve proj/demo 1",  # pasteable on any install; the agent's own card is not listed
    ]


def test_inbox_round_lists_answers_and_note_without_padding(registry, capsys):
    with registry.bus.open("w") as f:
        f.write(json.dumps({"ts": "2026-09-17T10:00:00Z", "event": "round_submitted", "by": "r@x",
                            "note": "Go ahead.", "answers": [
                                {"comment_id": "aaaaaaaaaaaa", "number": 1, "prompt": "Rename status?",
                                 "verdict": "accept", "text": "Yes, rename it."},
                                {"comment_id": "bbbbbbbbbbbb", "number": 2, "prompt": "Drop column?", "verdict": "comment"}]})
                + "\n")
    assert cli.cmd_inbox(_inbox()) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[:3] == ["round 2026-09-17T10:00Z, 2 answers · note: Go ahead.",
                                    '#1 accept "Rename status?" → Yes, rename it.', '#2 comment "Drop column?"']
    assert out.splitlines()[-1].endswith("resolve proj/demo 1 2") and "  " not in out


def test_inbox_verbose_keeps_the_padded_table(registry, capsys):
    assert cli.cmd_inbox(_inbox(verbose=True)) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 3  # two events + summary; seen_updated hidden
    assert "seen_updated" not in out
    assert "comment_created" in lines[0] and "aaaaaaaaaa" in lines[0] and "Rename status?" in lines[0]
    assert "round_submitted" in lines[1] and "accept" in lines[1]
    assert lines[2].strip() == (
        "decisions: 1 accept, 0 reject, 0 changes, 0 select, 0 comment; undecided: s:b")


def test_inbox_all_events_shows_bookkeeping(registry, capsys):
    cli.cmd_inbox(_inbox(all_events=True))
    assert "seen_updated" in capsys.readouterr().out


def test_inbox_json_keeps_raw_events(registry, capsys):
    cli.cmd_inbox(_inbox(json=True))
    payload = json.loads(capsys.readouterr().out)
    assert payload["event_count"] == 2
    assert payload["decisions"] == {
        "accept": 1, "reject": 0, "changes": 0, "comment": 0, "select": 0}
    assert payload["undecided"] == ["s:b"]
    assert payload["events"][0]["event"] == "comment_created"


def test_unread_cursor_is_per_session(registry, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-one")
    cli.cmd_inbox(_inbox(unread=True))
    first = capsys.readouterr().out
    assert "round_submitted" in first
    cursor = cli.BUS_OFFSET_ROOT / "sess-one" / "proj" / "demo.offset"
    assert cursor.exists()

    cli.cmd_inbox(_inbox(unread=True))
    assert "(no new events)" in capsys.readouterr().out
    assert any('"inbox_read"' in line for line in registry.bus.read_text().splitlines())

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-two")
    cli.cmd_inbox(_inbox(unread=True))
    assert "round_submitted" in capsys.readouterr().out


def test_a_round_arriving_during_inbox_reporting_stays_unread(registry, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-owner")
    original = cli._bus_emit
    before = registry.bus.stat().st_size
    def emit(path, event):
        if event["event"] == "inbox_read":
            original(path, {"event": "round_submitted", "round_id": "new-concurrent-round", "slug": "demo"})
        original(path, event)
    monkeypatch.setattr(cli, "_bus_emit", emit)
    cli.cmd_inbox(_inbox(unread=True))
    capsys.readouterr()
    cursor = cli._offset_file("proj", "demo", "sess-owner")
    assert int(cursor.read_text()) == before
    cli.cmd_inbox(_inbox(unread=True, json=True))
    result = json.loads(capsys.readouterr().out)
    assert any(e.get("round_id") == "new-concurrent-round" for e in result["events"])


def test_owner_replays_the_backlog_and_a_bystander_starts_at_the_legacy_cursor(registry, monkeypatch, capsys):
    legacy = cli.BUS_OFFSET_ROOT / "proj" / "demo.offset"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(str(registry.bus.stat().st_size))

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-owner")
    cli.cmd_inbox(_inbox(unread=True))
    assert "round_submitted" in capsys.readouterr().out

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-bystander")
    cli.cmd_inbox(_inbox(unread=True))
    assert "(no new events)" in capsys.readouterr().out


def test_cards_lists_verdicts_without_touching_a_cursor(registry, capsys):
    assert cli.cmd_cards(SimpleNamespace(slug="demo", project=None, json=False)) == 0
    out = capsys.readouterr().out
    assert "2 decision card(s)" in out
    assert "aaaaaaaaaaaa" in out and "accept" in out
    assert "bbbbbbbbbbbb" in out and "—" in out
    assert "undecided: s:b" in out
    assert not (cli.BUS_OFFSET_ROOT).exists()


def test_answer_in_words_is_not_reported_undecided(registry, capsys):
    path = registry.slug_dir / "comments.json"
    store = json.loads(path.read_text(encoding="utf-8"))
    store["anchors"]["s:b"][0]["decision"] = {
        "verdict": "comment",
        "text": "Use the existing workspace.",
        "ts": "2026-09-17T10:30:00Z",
        "by": "r@x",
    }
    path.write_text(json.dumps(store), encoding="utf-8")

    assert cli.cmd_cards(SimpleNamespace(
        slug="demo", project=None, json=False,
    )) == 0
    assert "undecided: none" in capsys.readouterr().out


def test_cards_and_inbox_exclude_resolved_prior_round_comment_cards(
        registry, capsys):
    path = registry.slug_dir / "comments.json"
    store = json.loads(path.read_text(encoding="utf-8"))
    store["anchors"]["s:old"] = [{
        "id": "cccccccccccc",
        "anchor_id": "s:old",
        "text": "Old question",
        "status": "resolved_in_version",
        "version": "v1",
        "resolved_in_version": "v2",
        "resolution_anchor_id": "s:a",
        "decision_request": {"prompt": "Old question?"},
        "decision": {
            "verdict": "comment",
            "text": "Please account for this.",
            "ts": "2026-09-17T10:30:00Z",
            "by": "r@x",
        },
    }]
    path.write_text(json.dumps(store), encoding="utf-8")

    assert cli.cmd_cards(SimpleNamespace(
        slug="demo", project=None, json=True,
    )) == 0
    cards = json.loads(capsys.readouterr().out)
    assert {card["id"] for card in cards} == {"aaaaaaaaaaaa", "bbbbbbbbbbbb"}

    assert cli.cmd_inbox(_inbox(json=True)) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["card_count"] == 2
    assert summary["undecided"] == ["s:b"]


def test_unknown_slug_lists_the_registered_ones(registry, capsys):
    assert cli.cmd_cards(SimpleNamespace(slug="nope", project=None, json=False)) == 2
    err = capsys.readouterr().err
    assert "no page registered as 'nope'" in err
    assert "proj/demo" in err


def test_a_slug_under_two_projects_prefers_this_sessions_page(monkeypatch, capsys):
    """"registered under more than one project" stopped rounds cold even
    when one of the two rows was a leftover nobody owned."""
    mine = {"slug": "demo", "owner_session": "sess-me", "pid": 0}
    other = {"slug": "demo", "owner_session": "sess-other", "pid": 0}
    monkeypatch.setattr(cli, "_registry_entries",
                        lambda: [("a", "demo", other), ("b", "demo", mine)])
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-me")
    assert cli._resolve_slug("demo")[0] == "b"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-nobody")
    assert cli._resolve_slug("demo") is None
    assert "more than one project" in capsys.readouterr().err


def test_inbox_hides_this_sessions_own_echo(registry, monkeypatch, capsys):
    """Reading a round back replayed every card the session had just posed
    ahead of the verdicts it was waiting for."""
    with registry.bus.open("a") as f:
        f.write(json.dumps({"ts": "2026-09-17T11:00:00Z", "event": "comment_resolved",
                            "comment_id": "bbbbbbbbbbbb", "session_id": "sess-me",
                            "author": "agent:claude"}) + "\n")
        f.write(json.dumps({"ts": "2026-09-17T11:00:01Z", "event": "version_published",
                            "owner_session": "sess-me"}) + "\n")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-me")
    cli.cmd_inbox(_inbox())
    out = capsys.readouterr().out
    assert "comment_resolved" not in out and "version_published" not in out
    assert "round_submitted" in out


def test_inbox_prints_a_reviewers_answer_whole(registry, capsys):
    words = "in addition to your recommendation, " * 8
    store = json.loads((registry.slug_dir / "comments.json").read_text())
    store["anchors"]["s:a"][0]["decision"] = {"verdict": "comment", "text": words, "by": "r@x"}
    (registry.slug_dir / "comments.json").write_text(json.dumps(store))
    with registry.bus.open("a") as f:
        f.write(json.dumps({"ts": "2026-09-17T12:00:00Z", "event": "round_submitted",
                            "comment_id": "aaaaaaaaaaaa", "author": "r@x",
                            "decision": "comment"}) + "\n")
    cli.cmd_inbox(_inbox())
    assert words.strip() in capsys.readouterr().out
    cli.cmd_inbox(_inbox(json=True))
    payload = json.loads(capsys.readouterr().out)
    assert payload["events"][-1]["decision_text"] == words


def test_project_slash_slug_and_swapped_forms_resolve(registry):
    assert cli._resolve_slug("proj/demo")[1] == "demo"
    assert cli._resolve_slug("demo/proj")[1] == "demo"
    assert cli._resolve_slug("demo", "proj")[0] == "proj"


# ── ask against a live server ────────────────────────────────────────────

def _last_line(capsys) -> str:
    """The in-process server logs each request to stdout; the command's own
    JSON is the final line."""
    return capsys.readouterr().out.strip().splitlines()[-1]


@pytest.fixture
def served(tmp_path, monkeypatch):
    slug_dir = tmp_path / "pages" / "live"
    slug_dir.mkdir(parents=True)
    (slug_dir / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {}, "archived": {}}))
    (slug_dir / "current.meta.json").write_text(json.dumps({"current": "v2", "history": []}))
    (slug_dir / "versions").mkdir()
    (slug_dir / "versions" / "v2.html").write_text('<p data-anchor-id="s:a">A</p><p data-anchor-id="s:b">B</p>')
    bus_dir = tmp_path / "bus" / "proj"
    handler = make_handler(artifact_dir=slug_dir, public_base_path="", slug="live",
                           bus_dir=bus_dir)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    record = {"slug": "live", "slug_dir": str(slug_dir), "project": "proj",
              "port": httpd.server_address[1],
              "local_url": f"http://127.0.0.1:{httpd.server_address[1]}/",
              "bus_file": str(bus_dir / "live.ndjson")}
    monkeypatch.setattr(cli, "_registry_entries", lambda: [("proj", "live", record)])
    try:
        yield SimpleNamespace(slug_dir=slug_dir, record=record, bus=bus_dir / "live.ndjson")
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def test_ask_of_shown_version_is_refused_without_writing(served, tmp_path, capsys):
    cards = tmp_path / "cards.json"
    cards.write_text(json.dumps([{"anchor_id": "s:a", "decision_request": {
        "prompt": "A?", "evidence": [{"anchor": "s:a"}]}}]))
    before = (served.slug_dir / "comments.json").read_bytes()
    args = SimpleNamespace(slug="live", project=None, from_file=str(cards), version=None,
                           author="agent:test", json=True)
    assert cli.cmd_ask(args) == 2
    assert "immutable; use v3" in capsys.readouterr().err
    assert (served.slug_dir / "comments.json").read_bytes() == before


def test_ask_shown_version_preserves_source_and_existing_cards(served, tmp_path, capsys):
    code, first = cli._api(served.record, "POST", "/api/comments",
                           {"anchor_id": "s:a", "number": 10, "text": "Existing card"}, "agent:other")
    assert code == 201
    cards = tmp_path / "cards.json"
    cards.write_text(json.dumps([{"number": 10, "anchor_id": "s:b", "decision_request": {
        "prompt": "Another card?", "evidence": [{"anchor": "s:b"}]}}]))
    source = cards.read_bytes()
    before = (served.slug_dir / "comments.json").read_bytes()
    args = SimpleNamespace(slug="live", project=None, from_file=str(cards), version=None,
                           author="agent:test", json=False)
    assert cli.cmd_ask(args) == 2
    error = capsys.readouterr().err
    assert "immutable; use v3" in error
    assert cards.read_bytes() == source and (served.slug_dir / "comments.json").read_bytes() == before


def test_ask_rejects_a_card_without_anchor(served, tmp_path, capsys):
    cards = tmp_path / "cards.json"
    cards.write_text(json.dumps([{"text": "no anchor"}]))
    args = SimpleNamespace(slug="live", project=None, from_file=str(cards), version=None,
                           author=None, json=False)
    assert cli.cmd_ask(args) == 2
    assert "has no anchor_id" in capsys.readouterr().err


def test_addressed_goes_through_the_api_with_session_header(served, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-agent")
    code, comment = cli._api(served.record, "POST", "/api/comments",
                             {"anchor_id": "s:z", "text": "hi"}, "reviewer@example.com")
    assert code == 201
    args = SimpleNamespace(slug="proj/live", project=None, comment_id=comment["id"],
                           response="done", author="agent:test")
    assert cli.cmd_addressed(args) == 0
    assert _last_line(capsys) == f"addressed {comment['id']} #1"
    store = json.loads((served.slug_dir / "comments.json").read_text())
    updated = store["anchors"]["s:z"][0]
    assert updated["status"] == "addressed_by_agent" and updated["response_text"] == "done"
    events = [json.loads(line) for line in served.bus.read_text().splitlines()]
    assert events[-1]["event"] == "comment_updated" and events[-1]["session_id"] == "sess-agent"

    args.json = True
    assert cli.cmd_addressed(args) == 0
    assert json.loads(_last_line(capsys))["status"] == "addressed_by_agent"


def _posted(served, anchor="s:z"):
    code, comment = cli._api(served.record, "POST", "/api/comments",
                             {"anchor_id": anchor, "text": "hi"}, "reviewer@example.com")
    assert code == 201
    return comment["id"]


def test_one_publish_closes_the_round_in_the_version_it_shows(served, monkeypatch, capsys):
    from agent_annotate import pagegen
    first, second = _posted(served, "s:a"), _posted(served, "s:b")
    shown = []
    monkeypatch.setattr(pagegen, "cmd_new", lambda args: shown.append(args) or setattr(args, "candidate_version", "v2"))

    def status():
        store = json.loads((served.slug_dir / "comments.json").read_text())
        return {c["id"]: (c["status"], c.get("resolved_in_version")) for cs in store["anchors"].values() for c in cs}

    # every handle is checked first: a wrong one publishes nothing and closes nothing
    args = cli.build_parser().parse_args(["publish", "proj/live", "--from", "-", "--resolves", "1", "99"])
    assert cli.run_command(args) == 2 and not shown
    assert "nothing was published or resolved" in capsys.readouterr().err
    assert status() == {first: ("open", None), second: ("open", None)}

    args = cli.build_parser().parse_args(["publish", "proj/live", "--section", "Results", "--from", "-",
                                          "--resolves", "1", "2"])
    assert cli.run_command(args) == 0 and len(shown) == 1
    assert capsys.readouterr().out.strip().splitlines() == ["v2 live · resolved #1–#2"]
    assert status() == {first: ("resolved_in_version", "v2"), second: ("resolved_in_version", "v2")}
    assert cli.cmd_publish(cli.build_parser().parse_args(["publish", "proj/live", "--resolves", "1"])) == 2


def test_addressing_a_confirmed_item_is_a_noop_not_an_error(served, capsys):
    """"cannot demote user_confirmed" was a failure agents retried; the
    reviewer had already closed the item, so there is nothing to do."""
    cid = _posted(served)
    cli._api(served.record, "PUT", f"/api/comments/{cid}", {"status": "user_confirmed"},
             "reviewer@example.com")
    args = SimpleNamespace(slug="live", project=None, comment_id=cid, response=None,
                           author="agent:test", json=False)
    assert cli.cmd_addressed(args) == 0
    assert "already confirmed" in _last_line(capsys)


def test_resolving_into_a_missing_anchor_names_the_closest_ones(served, capsys):
    (served.slug_dir / "versions").mkdir(exist_ok=True)
    (served.slug_dir / "versions" / "v2.html").write_text(
        '<p data-anchor-id="s:scope:p1"></p><p data-anchor-id="s:scope:p2"></p>')
    cid = _posted(served)
    args = SimpleNamespace(slug="live", project=None, comment_id=cid, in_version="v2",
                           anchor="s:scope", response=None, author="agent:test", json=False)
    assert cli.cmd_resolve(args) == 2
    err = capsys.readouterr().err
    assert "resolution target anchor not found" in err
    assert "closest anchors in v2: s:scope:p1, s:scope:p2" in err

    args.anchor = "s:scope:p1"
    assert cli.cmd_resolve(args) == 0
    assert _last_line(capsys) == f"resolved {cid} #1 → v2 s:scope:p1"


def test_resolving_into_an_ungenerated_version_says_so(served, capsys):
    cid = _posted(served)
    args = SimpleNamespace(slug="live", project=None, comment_id=cid, in_version="v9",
                           anchor="s:a", response=None, author="agent:test", json=False)
    assert cli.cmd_resolve(args) == 2
    assert "version v9 has no page yet" in capsys.readouterr().err


def test_submitted_round_note_is_printed_whole():
    note = "Keep every reviewer instruction. " * 20
    assert note.strip() in cli._inbox_line({"event":"round_submitted","note":note,"by":"reviewer@example.com"})


def test_a_comment_on_an_image_carries_its_img_id_into_the_inbox_and_round():
    from agent_annotate.sync_server import _push_answers
    target = {"schema": 1, "css": "img:nth-of-type(1)", "offset": {"dx": 0.2, "dy": 0.6}, "image": "F665",
              "image_src": "assets/f665a6bf0296-flow.png"}
    line = cli._inbox_line({"event": "comment_created", "comment_id": "c1", "target": target},
                           {"c1": ("This arrow skips the code step", "")})
    assert "IMG F665 (assets/f665a6bf0296-flow.png) This arrow skips the code step" in line
    answers = _push_answers([{"id": "c1", "text": "This arrow skips the code step", "author": "r@example.com",
                              "target": target}])
    assert answers[0]["image"] == "F665" and answers[0]["image_src"] == "assets/f665a6bf0296-flow.png"
    lines = cli._round_lines({"event": "round_submitted", "answers": answers})
    assert "IMG F665 (assets/f665a6bf0296-flow.png) " in lines[0] and "This arrow skips the code step" in lines[0]
    plain = cli._inbox_line({"event": "comment_created", "comment_id": "c2", "target": {"image": "<b>"}},
                            {"c2": ("Words", "")})
    assert "IMG" not in plain
    outside = cli._inbox_line({"event": "comment_created", "comment_id": "c3",
                               "target": {"image": "F665", "image_src": "../secret.png"}}, {"c3": ("Words", "")})
    assert "IMG F665 Words" in outside            # a path outside the page is not printed


def test_deferred_verdict_is_labelled_unsent_in_inbox():
    assert "accept (unsent)" in cli._inbox_line({"event": "comment_updated", "decision": "accept",
                                                "deferred": True, "author": "reviewer@example.com"})


def test_short_resolve_uses_item_number_current_version_and_own_anchor(served, capsys):
    cid = _posted(served, anchor="d:q1")
    store_path = served.slug_dir / "comments.json"
    store = json.loads(store_path.read_text())
    card = store["anchors"]["d:q1"][0]
    card.update(number=7, decision_request={"prompt": "Which rollout?"},
                decision={"verdict": "select", "text": "Two weeks", "by": "reviewer@example.com"})
    store_path.write_text(json.dumps(store))
    # The result version deliberately omits the old question. Resolution is
    # explicit; the logical item anchor remains in its audited comment record.
    (served.slug_dir / "current.meta.json").write_text(json.dumps({"current": "v3"}))
    (served.slug_dir / "versions/v3.html").write_text('<p data-anchor-id="s:result">Two weeks</p>')
    args = cli.build_parser().parse_args(["resolve", "proj/live", "7", "--note", "Applied two weeks"])
    assert cli.cmd_resolve(args) == 0
    updated = json.loads(store_path.read_text())["anchors"]["d:q1"][0]
    assert updated["status"] == "resolved_in_version"
    assert updated["resolved_in_version"] == "v3" and updated["resolution_anchor_id"] == "d:q1"
    assert updated["response_text"] == "Applied two weeks"
    assert updated["decision"]["text"] == "Two weeks"
    assert cid in capsys.readouterr().out


def test_resolving_a_number_closes_every_open_copy_and_an_id_only_its_own(served):
    # agent-annotate-4jz7: FLD #39252 kept 104 open copies; resolve N closed only the newest.
    def copy(cid, version, anchor="d:q7", status="open"):
        return {"id": cid, "anchor_id": anchor, "number": 7, "version": version, "status": status,
                "author": "agent:test", "text": "Ship?", "decision_request": {"prompt": "Ship?"}}
    path = served.slug_dir / "comments.json"
    path.write_text(json.dumps({"schema_version": 2, "archived": {}, "anchors": {
        "d:q7": [copy("a", "v1"), copy("b", "v1", status="addressed_by_agent"), copy("c", "v2"), copy("d", "v2")],
        "s:a": [copy("other", "v2", anchor="s:a")]}}))
    def status():
        return {c["id"]: c["status"] for cs in json.loads(path.read_text())["anchors"].values() for c in cs}
    args = cli.build_parser().parse_args(["resolve", "proj/live", "a", "--anchor", "s:a"])
    assert cli.cmd_resolve(args) == 0
    assert status() == {"a": "resolved_in_version", "b": "addressed_by_agent", "c": "open", "d": "open", "other": "open"}
    assert cli._item_numbers(json.loads(path.read_text()))["c"] == 7
    assert cli.cmd_resolve(cli.build_parser().parse_args(["resolve", "proj/live", "7", "--anchor", "s:a"])) == 0
    # Closed copies and another card that shares the number on another anchor are left alone.
    assert status() == {"a": "resolved_in_version", "b": "addressed_by_agent", "c": "resolved_in_version",
                        "d": "resolved_in_version", "other": "open"}


def test_resolving_a_number_leaves_a_different_question_and_an_exact_numeric_id_alone(served):
    def card(cid, version, prompt="Ship?"):
        return {"id": cid, "anchor_id": "d:q7", "number": 7, "version": version, "status": "open",
                "author": "agent:test", "text": prompt, "decision_request": {"prompt": prompt}}
    path = served.slug_dir / "comments.json"
    def run(cards, handle="7"):
        path.write_text(json.dumps({"schema_version": 2, "archived": {}, "anchors": {"d:q7": cards}}))
        assert cli.cmd_resolve(cli.build_parser().parse_args(["resolve", "proj/live", handle, "--anchor", "s:a"])) == 0
        return {c["id"]: c["status"] for c in json.loads(path.read_text())["anchors"]["d:q7"]}
    # The same number asking a new question: the earlier question is not this one's copy.
    assert run([card("old", "v1"), card("new", "v2", "Ship the hotfix too?")]) == {
        "old": "open", "new": "resolved_in_version"}
    # A comment whose id is "7" and shows as #7: the id names that record only.
    assert run([card("a", "v1"), card("7", "v2")]) == {"a": "open", "7": "resolved_in_version"}
    # "#7" is always the number.
    assert run([card("a", "v1"), card("7", "v2")], "#7") == {"a": "resolved_in_version", "7": "resolved_in_version"}


def test_short_resolve_disambiguates_legacy_numbers_and_refuses_missing_current_page(served, capsys):
    first = _posted(served, anchor="s:a")
    second = _posted(served, anchor="s:b")
    path = served.slug_dir / "comments.json"
    store = json.loads(path.read_text())
    for items in store["anchors"].values():
        for item in items:
            item["number"] = 1
    path.write_text(json.dumps(store))
    expected = next(cid for cid, number in cli._item_numbers(store).items() if number == "1·2")
    args = cli.build_parser().parse_args(["resolve", "proj/live", "1·2"])
    assert cli.cmd_resolve(args) == 0
    assert args.comment_id == expected
    assert " #1·2 " in _last_line(capsys)
    before = path.read_bytes()
    (served.slug_dir / "current.meta.json").write_text(json.dumps({"current": "v9"}))
    args = cli.build_parser().parse_args(["resolve", "proj/live", first])
    assert cli.cmd_resolve(args) == 2 and "has no page" in capsys.readouterr().err
    assert path.read_bytes() == before
    assert second != first


def test_republishing_stable_card_number_keeps_one_card_and_resolves(served):
    item = {"anchor_id": "d:q10", "number": 10, "text": "Keep this question?",
            "version": "v1", "decision_request": {"prompt": "Keep this question?"}}
    (served.slug_dir / "versions/v1.html").write_text('<p data-anchor-id="d:q10">Question</p>')
    (served.slug_dir / "versions/v2.html").write_text('<p data-anchor-id="d:q10">Question</p>')
    (served.slug_dir / "current.meta.json").write_text(json.dumps({"history": []}))
    code, first = cli._api(served.record, "POST", "/api/comments/batch",
                           {"items": [item], "idempotency": "anchor"}, "agent:first")
    assert code == 200 and first["created"] == 1
    (served.slug_dir / "current.meta.json").write_text(json.dumps({"current": "v2"}))
    code, second = cli._api(served.record, "POST", "/api/comments/batch",
                            {"items": [{**item, "version": "v2"}], "idempotency": "anchor"}, "agent:second")
    assert code == 409 and "immutable" in second["error"]
    cards = cli._decision_cards(cli._load_store(served.record))
    assert [(c["id"], c["number"], c["version"]) for c in cards] == [(first["ids"][0], 10, "v1")]
    args = cli.build_parser().parse_args(["resolve", "proj/live", "10"])
    assert cli.cmd_resolve(args) == 0 and args.comment_id == first["ids"][0]


def test_resolve_checks_every_handle_before_writing_and_prints_one_receipt(served, capsys):
    first, second = _posted(served, anchor="s:a"), _posted(served, anchor="s:b")
    numbers = cli._item_numbers(cli._load_store(served.record))
    path = served.slug_dir / "comments.json"
    before = path.read_bytes()
    args = cli.build_parser().parse_args(["resolve", "proj/live", str(numbers[first]), "999", "--anchor", "s:a"])
    assert cli.run_command(args) == 2
    assert "item 999 not found" in capsys.readouterr().err and path.read_bytes() == before
    args = cli.build_parser().parse_args(["resolve", "proj/live", f"#{numbers[first]}", second, "--anchor", "s:a"])
    assert cli.run_command(args) == 0
    receipt = capsys.readouterr().out.strip().splitlines()[-1]
    assert receipt == f"resolved {cli._number_runs([numbers[first], numbers[second]])} in v2" and "http" not in receipt
    store = json.loads(path.read_text())
    assert [c["resolved_in_version"] for cs in store["anchors"].values() for c in cs] == ["v2", "v2"]


def test_verbose_resolve_keeps_the_linked_receipt(served, capsys):
    cid = _posted(served, anchor="s:a")
    args = cli.build_parser().parse_args(["resolve", "proj/live", cid, "--anchor", "s:a", "--verbose"])
    assert cli.run_command(args) == 0
    assert f"feedback={cid}" in capsys.readouterr().out.strip().splitlines()[-1]


def test_number_runs_compresses_consecutive_numbers():
    assert cli._number_runs([1, 2, 3, 7, "4·2", "abcdef123456"]) == "#1–#3 #7 #4·2 abcdef123456"
