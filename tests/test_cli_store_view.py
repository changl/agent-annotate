"""94wz: the agent CLI reads the comment store without a deep copy per comment.

FLD's 12,000 comments made `publish` spend 4 s printing its receipt, and `inbox --unread`
4 s building the agent's view three times. The commands must print, send and write exactly
what they did with the deep-copied view (main before 94wz), and leave the store unchanged.
"""

import json
from types import SimpleNamespace

import pytest

from agent_annotate import categories, cli, submitted

REVIEWER = "reviewer@example.test"
ANSWERED = {"verdict": "accept", "by": REVIEWER, "ts": "2026-01-01T00:00:00Z"}
AGENT_REPLY = {"author": "agent:test", "text": "Done", "ts": "2026-01-02T00:00:00Z"}
COMMENTS = 320


def _comment(k):
    """Every shape the agent's view rewrites, in turn."""
    base = {"id": f"c{k:03d}", "anchor_id": f"d:q{k % 80}", "version": ("v1", "v2", "v3")[k % 3],
            "created_at": f"2026-01-01T00:{k // 60:02d}:{k % 60:02d}Z", "replies": []}
    if k % 16:
        base["number"] = k + 1  # the others are allocated
    card = {**base, "author": "agent:test", "text": f"Card {k}?", "status": "open",
            "decision_request": {"prompt": f"Q{k}: keep {k}?", "options": [{"id": "a", "label": "A"}]}}
    pending = {"verdict": "comment", "text": f"Why {k}", "by": REVIEWER, "ts": "2026-01-03T00:00:00Z",
               "round_pending": True}
    kind = k % 8
    if kind == 0:
        return card
    if kind == 1:
        return {**card, "status": "user_confirmed", "decision": dict(ANSWERED)}
    if kind == 2:  # a second answer waiting for Send
        return {**card, "decision": pending, "decision_history": [dict(ANSWERED), pending],
                "replies": [AGENT_REPLY, {"author": REVIEWER, "text": f"Why {k}", "ts": pending["ts"]}]}
    if kind == 3:
        withdrawn = {**card, "status": "addressed_by_agent",
                     "withdrawn": {"reason": "moot", "ts": "2026-01-02T00:00:00Z", "by": "agent:test",
                                   "decision_request": card["decision_request"]}}
        del withdrawn["decision_request"]
        return withdrawn
    if kind == 4:  # a sent note with a sent and an unsent reply
        return {**base, "author": REVIEWER, "text": f"Note {k}", "status": "open", "flagged_for_session": True,
                "flagged_at": "2026-01-02T00:00:00Z", "answer_later": True,
                "replies": [AGENT_REPLY, {"author": REVIEWER, "text": "sent", "sent_at": "2026-01-02T00:00:00Z"},
                            {"author": REVIEWER, "text": "draft", "sent_at": None}]}
    if kind == 5:  # never sent: hidden from the agent
        return {**base, "author": REVIEWER, "text": f"Draft {k}", "status": "open"}
    if kind == 6:  # the reviewer drafts over a card the agent has fixed and replied to since
        fixed = {"by": "agent:test", "ts": "2026-01-04T00:00:00Z", "note": "fixed"}
        return {**card, "decision": pending, "response_text": f"Fixed {k}", "fixed": fixed, "fixed_history": [fixed],
                "agent_snapshot": {**card, "decision": dict(ANSWERED), "status": "user_confirmed",
                                   "replies": [AGENT_REPLY]},
                "replies": [AGENT_REPLY, {"author": "agent:test", "text": "More", "ts": "2026-01-05T00:00:00Z"}]}
    # A resolved item reopened in a round not yet sent, under a number another item also claims.
    return {**card, "number": k // 8 + 1, "status": "resolved_in_version", "resolved_in_version": "v2",
            "decision": dict(ANSWERED), "round_pending": True, "flagged_at": "2026-01-05T00:00:00Z",
            "reopened": [{"ts": "2026-01-01T00:00:00Z"}, {"ts": "2026-01-09T00:00:00Z"}],
            "fixed_history": [{"by": "agent:test", "ts": "2026-01-04T00:00:00Z"}]}


def _store():
    anchors = {}
    for k in range(COMMENTS):
        comment = _comment(k)
        anchors.setdefault(comment["anchor_id"], []).append(comment)
    archived = [{"id": f"a{i}", "anchor_id": "d:old", "version": "v1", "number": 500 + i, "author": "agent:test",
                 "status": "archived", "text": f"Old {i}?", "decision": dict(ANSWERED),
                 "decision_request": {"prompt": f"Old {i}?"}} for i in range(6)]
    archived.append({**archived[0], "id": "a-snap", "number": 510, "decision": {**ANSWERED, "round_pending": True},
                     "agent_snapshot": {**archived[0], "id": "a-snap", "number": 510}})
    return {"schema_version": 2, "anchors": anchors, "archived": {"d:old": archived}}


def _events():
    created = [{"ts": "2026-01-01T00:00:00Z", "event": "comment_created", "slug": "demo", "comment_id": f"c{k:03d}",
                "anchor_id": f"d:q{k}", "author": "agent:test", "version": "v1"} for k in range(12)]
    return created + [
        {"ts": "2026-01-02T00:00:00Z", "event": "comment_created", "slug": "demo", "comment_id": "c004",
         "author": REVIEWER, "text": "Note 4"},
        {"ts": "2026-01-03T00:00:00Z", "event": "round_submitted", "slug": "demo", "author": REVIEWER,
         "note": "Round note", "answers": [
             {"comment_id": "c001", "number": 2, "verdict": "accept", "prompt": "Q1: keep 1?", "text": ""},
             {"comment_id": "c009", "number": 10, "verdict": "comment", "prompt": "Q9: keep 9?", "text": "Why"}]},
        {"ts": "2026-01-03T00:00:01Z", "event": "comment_updated", "slug": "demo", "comment_id": "c017",
         "author": REVIEWER, "decision": "accept"},
        {"ts": "2026-01-03T00:00:02Z", "event": "comment_updated", "slug": "demo", "comment_id": "c002",
         "author": REVIEWER, "decision": "comment", "deferred": True},
        {"ts": "2026-01-03T00:00:03Z", "event": "seen_updated", "slug": "demo", "author": REVIEWER},
    ]


def _page(tmp_path, monkeypatch):
    slug_dir = tmp_path / "pages" / "demo"
    slug_dir.mkdir(parents=True)
    (slug_dir / "comments.json").write_text(json.dumps(_store()))
    (slug_dir / "current.meta.json").write_text(json.dumps(
        {"current": "v3", "history": [{"version": v} for v in ("v1", "v2", "v3")]}))
    bus = tmp_path / "bus" / "proj" / "demo.ndjson"
    bus.parent.mkdir(parents=True)
    bus.write_text("".join(json.dumps(e) + "\n" for e in _events()))
    record = {"slug": "demo", "slug_dir": str(slug_dir), "project": "proj", "pid": 0, "port": 18799,
              "local_url": "http://localhost:18799/", "bus_file": str(bus), "owner_session": "sess-owner"}
    monkeypatch.setattr(cli, "_registry_entries", lambda: [("proj", "demo", record)])
    monkeypatch.setattr(cli, "BUS_OFFSET_ROOT", tmp_path / "offsets")
    monkeypatch.setattr(cli, "_now_iso", lambda: "2026-12-03T00:00:00Z")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-owner")
    return record


def _as_main(monkeypatch):
    """The read path before 94wz: a deep-copied view per read, every unread signature, a second store read."""
    view, count, counts = submitted.store_view, categories.tally, cli._category_counts
    monkeypatch.setattr(submitted, "store_view", lambda store, shared=False: view(store))
    monkeypatch.setattr(categories, "tally", lambda store, versions, rows=None, unread=True: count(store, versions, rows))
    monkeypatch.setattr(cli, "_category_counts", lambda record, store=None: counts(record))


def _run(tmp_path, monkeypatch, capsys, main=False):
    """Every command on the read path; returns what each printed, what it sent, and the files it wrote."""
    root = tmp_path / ("main" if main else "head")
    record = _page(root, monkeypatch)
    if main:
        _as_main(monkeypatch)
    sent = []
    monkeypatch.setattr(cli, "_api", lambda record, method, path, body, author, **kw:
                        sent.append((method, path, body)) or (200, {"ok": True}))
    parse = cli.build_parser().parse_args

    def inbox(**over):
        return cli.cmd_inbox(SimpleNamespace(**{"slug": "demo", "project": None, "unread": False, "json": False,
                                                "all_events": False, **over}))

    def receipt(cmd):
        line = cli._short_receipt(SimpleNamespace(cmd=cmd, candidate_version=None, version="v3", publish=False,
                                                  section_title=None, kept=None), record)
        print(line)
        return 0

    def then_receipt(argv):
        args = parse(argv)
        rc = args.func(args)
        print(cli._short_receipt(args, record))
        return rc

    calls = {
        "inbox": lambda: inbox(),
        "inbox_verbose": lambda: inbox(verbose=True),
        "inbox_json_all": lambda: inbox(json=True, all_events=True),
        "inbox_review_json": lambda: inbox(json=True, category="review"),
        "inbox_unread_json": lambda: inbox(unread=True, json=True),
        "inbox_unread_again": lambda: inbox(unread=True),
        "cards": lambda: cli.cmd_cards(parse(["cards", "proj/demo"])),
        "cards_json": lambda: cli.cmd_cards(parse(["cards", "proj/demo", "--json"])),
        "publish_receipt": lambda: receipt("publish"),
        "ask_receipt": lambda: receipt("ask"),
        "resolve": lambda: then_receipt(["resolve", "proj/demo", "#2", "c009", "18", "--response", "Done"]),
        "withdraw": lambda: then_receipt(["withdraw", "proj/demo", "9", "--why", "moot"]),
        "withdraw_dry_run": lambda: then_receipt(["withdraw", "proj/demo", "c024", "--why", "moot", "--dry-run"]),
    }
    printed = {}
    for name, call in calls.items():
        rc = call()
        out = capsys.readouterr()
        printed[name] = (rc, out.out, out.err)
    files = {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    monkeypatch.undo()
    return printed, sent, files


def test_read_commands_print_send_and_write_what_the_deep_copied_view_did(tmp_path, monkeypatch, capsys):
    main = _run(tmp_path, monkeypatch, capsys, main=True)
    head = _run(tmp_path, monkeypatch, capsys)
    for name, (rc, out, err) in main[0].items():
        assert head[0][name] == (rc, out, err), name
    assert head[1] == main[1]
    assert head[2] == main[2]
    # The run exercised what it claims: cards listed, three items resolved, one withdrawn, the cursor moved.
    printed = head[0]
    assert printed["resolve"][0] == 0 and "resolved #2 #10·2 #18 in v3" in printed["resolve"][1]
    assert printed["withdraw"][0] == 0 and [s[2] for s in head[1]][-1] == {"decision_request": None,
                                                                         "withdraw_reason": "moot"}
    assert "dry run: would withdraw question c024" in printed["withdraw_dry_run"][1]
    assert json.loads(printed["cards_json"][1]) and "cards #" in printed["publish_receipt"][1]
    assert json.loads(printed["inbox_unread_json"][1])["event_count"] > 0
    assert "offsets/sess-owner/proj/demo.offset" in head[2]


def test_read_commands_do_not_deep_copy_or_change_the_store(tmp_path, monkeypatch, capsys):
    copies = []
    real = submitted.deepcopy
    loaded = []
    load = cli._load_store

    def counted(value, *a):
        copies.append(1)
        return real(value, *a)

    def remembered(record, **kwargs):
        store = load(record, **kwargs)
        loaded.append((store, json.dumps(store, sort_keys=True)))
        return store

    with monkeypatch.context() as m:
        m.setattr(submitted, "deepcopy", counted)
        _run(tmp_path / "main", m, capsys, main=True)
    assert len(copies) > 10 * COMMENTS  # the counter sees the deep-copied view

    copies.clear()
    monkeypatch.setattr(submitted, "deepcopy", counted)
    monkeypatch.setattr(cli, "_load_store", remembered)
    _run(tmp_path, monkeypatch, capsys)
    # One copy of copy.json's blocks per category count, none per comment.
    assert len(copies) <= 3
    assert len(loaded) >= 10
    for store, before in loaded:
        assert json.dumps(store, sort_keys=True) == before  # nothing wrote into the shared view


def test_a_snapshot_with_scalar_replies_loads_as_on_main():
    """A v2 store admits an archived snapshot whose replies is 1. Main reads it lazily: with no agent
    reply to merge, the view is the snapshot as stored; with one, `in` raises TypeError."""
    old = {"id": "old", "anchor_id": "d:q2", "author": "agent:test", "status": "archived",
           "decision_request": {"prompt": "Old?"}}
    archived = {**old, "replies": [], "agent_snapshot": {**old, "replies": 1}}
    store = {"schema_version": 2, "anchors": {}, "archived": {"d:q2": [archived]}}
    before = json.dumps(store, sort_keys=True)
    for shared in (False, True):
        view = submitted.store_view(store, shared)
        assert view == {**store, "archived": {"d:q2": [{**old, "replies": 1}]}}  # main's result
        assert json.dumps(store, sort_keys=True) == before
    archived["replies"] = [AGENT_REPLY]
    for shared in (False, True):
        with pytest.raises(TypeError):
            submitted.store_view(store, shared)
