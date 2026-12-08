"""The UserPromptSubmit hook keeps one cursor per session and never touches
the inbox cursor.

v2.18 shared a single cursor per slug between the hook and `inbox --unread`,
so whichever session was prompted first consumed everybody's delta and 22 of
22 observed `inbox --unread` calls answered "(no new events)". These tests run
the packaged hook the way Claude Code does — a subprocess with the payload on
stdin — against a fixture estate.
"""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "src" / "agent_annotate" / "hooks" / "check_comment_bus.py"


def _estate(tmp_path, owner=None, legacy_offset=None):
    bus_root = tmp_path / "bus"
    state = tmp_path / "state"
    slug_dir = tmp_path / "pages" / "demo"
    slug_dir.mkdir(parents=True)
    (slug_dir / "current.meta.json").write_text('{"name":"Demo workspace"}')
    (bus_root / "proj").mkdir(parents=True)
    state.mkdir()
    record = {"slug": "demo", "slug_dir": str(slug_dir), "project": "proj",
              "bus_file": str(bus_root / "proj" / "demo.ndjson")}
    if owner:
        record["owner_session"] = owner
    (state / "proj.json").write_text(json.dumps({"project": "proj", "slugs": {"demo": record}}))
    (slug_dir / "comments.json").write_text(json.dumps({
        "schema_version": 2,
        "anchors": {
            "s:a": [{"id": "aaaaaaaaaaaa", "anchor_id": "s:a", "text": "A?", "status": "open",
                     "decision_request": {"prompt": "A?"},
                     "decision": {"verdict": "accept", "ts": "2026-09-17T10:00:00Z", "by": "r@x"}}],
            "s:b": [{"id": "bbbbbbbbbbbb", "anchor_id": "s:b", "text": "B?", "status": "open",
                     "decision_request": {"prompt": "B?"}}],
        },
        "archived": {},
    }))
    bus = bus_root / "proj" / "demo.ndjson"
    lines = [
        {"ts": "2026-09-17T09:00:00Z", "event": "comment_created", "slug": "demo",
         "comment_id": "aaaaaaaaaaaa", "anchor_id": "s:a", "author": "agent:test"},
        {"ts": "2026-09-17T09:00:01Z", "event": "seen_updated", "slug": "demo", "author": "r@x"},
        {"ts": "2026-09-17T10:00:00Z", "event": "comment_updated", "slug": "demo",
         "comment_id": "aaaaaaaaaaaa", "anchor_id": "s:a", "author": "r@x", "decision": "accept"},
        {"ts": "2026-09-17T10:00:00Z", "event": "session_push", "slug": "demo",
         "comment_ids": ["aaaaaaaaaaaa"], "author": "r@x", "delivery": "queued"},
        {"ts": "2026-09-17T10:00:05Z", "event": "comment_reply", "slug": "demo",
         "comment_id": "aaaaaaaaaaaa", "anchor_id": "s:a", "author": "r@x"},
    ]
    bus.write_text("".join(json.dumps(x) + "\n" for x in lines))
    if legacy_offset is not None:
        legacy = state / "bus-offsets" / "proj" / "demo.offset"
        legacy.parent.mkdir(parents=True)
        legacy.write_text(str(legacy_offset))
    return bus_root, state, bus


def _run(bus_root, state, session, extra_env=None, as_script=False):
    env = os.environ.copy()
    env["ANNOTATE_BUS_ROOT"] = str(bus_root)
    env["ANNOTATE_STATE_DIR"] = str(state)
    env.pop("ANNOTATE_STATE_ROOT", None)
    env.update(extra_env or {})
    argv = [sys.executable, str(HOOK)] if as_script else [sys.executable, "-m", "agent_annotate.hooks.check_comment_bus"]
    proc = subprocess.run(argv, input=json.dumps({"session_id": session, "cwd": "/tmp"}),
                          capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _hook_cursor(state, session):
    return state / "hook-offsets" / session / "proj" / "demo.offset"


def test_two_sessions_do_not_consume_each_other(tmp_path):
    bus_root, state, bus = _estate(tmp_path)

    out_a = _run(bus_root, state, "sess-A")
    assert "[annotate] Demo workspace: 1 reviewer event(s)" in out_a, out_a
    assert "aaaaaaaaaaaa accept" in out_a
    assert "undecided: 1 of 2 cards" in out_a
    assert "inbox proj/demo --unread" in out_a

    # A's notice advanced only A's cursor. B still sees the same delta.
    out_b = _run(bus_root, state, "sess-B")
    assert "1 reviewer event(s)" in out_b, out_b

    assert _hook_cursor(state, "sess-A").exists()
    assert _hook_cursor(state, "sess-B").exists()
    assert not (state / "bus-offsets").exists(), "the hook must never write the inbox cursor"

    # Second prompt in A: nothing new.
    assert _run(bus_root, state, "sess-A").strip() == ""

    notices = [json.loads(line) for line in bus.read_text().splitlines() if '"notice_emitted"' in line]
    assert [n["session_id"] for n in notices] == ["sess-A", "sess-B"]


def test_a_new_session_is_seeded_from_the_legacy_cursor(tmp_path):
    """A cursor a session has never held starts where the v2.18 shared cursor
    was, never at zero — otherwise every live session replays every page's
    history on the turn this ships."""
    bus_root, state, bus = _estate(tmp_path, legacy_offset=None)
    size = bus.stat().st_size
    bus_root, state, bus = _estate(tmp_path / "again", legacy_offset=size)
    # Nothing after the legacy cursor: silence, and no history replayed.
    assert _run(bus_root, state, "sess-new").strip() == ""
    with bus.open("a") as fh:
        fh.write(json.dumps({"ts": "2026-09-17T11:00:00Z", "event": "session_push", "slug": "demo",
                             "comment_ids": ["bbbbbbbbbbbb"], "comment_id": "bbbbbbbbbbbb", "anchor_id": "s:b", "author": "r@x"}) + "\n")
    out = _run(bus_root, state, "sess-new")
    assert "1 reviewer event(s)" in out, out
    assert int(_hook_cursor(state, "sess-new").read_text()) >= bus.stat().st_size - 1


def test_owner_targeting_silences_bystanders(tmp_path):
    bus_root, state, _ = _estate(tmp_path, owner="sess-owner")
    assert "reviewer event" in _run(bus_root, state, "sess-owner")
    assert _run(bus_root, state, "sess-other").strip() == ""
    assert "reviewer event" in _run(bus_root, state, "sess-other", {"ANNOTATE_HOOK_ALL": "1"})


def test_a_withdrawn_card_is_not_undecided_in_the_notice(tmp_path):
    bus_root, state, _ = _estate(tmp_path)
    registry = json.loads((state / "proj.json").read_text())
    comments = Path(registry["slugs"]["demo"]["slug_dir"]) / "comments.json"
    store = json.loads(comments.read_text())
    store["anchors"]["s:b"][0]["status"] = "addressed_by_agent"
    comments.write_text(json.dumps(store))
    out = _run(bus_root, state, "sess-A")
    assert "undecided: 0 of 1 cards" in out, out


def test_a_retired_page_notifies_nobody(tmp_path):
    """Retiring moves the row out of state/<project>.json; its bus stays.
    With no row there is no owner, and the backlog used to go to everyone."""
    bus_root, state, _ = _estate(tmp_path, owner="sess-owner")
    (state / "proj.json").write_text(json.dumps({"project": "proj", "slugs": {}}))
    assert _run(bus_root, state, "sess-owner").strip() == ""
    assert _run(bus_root, state, "sess-other").strip() == ""


def test_inbox_cursor_is_read_but_never_written(tmp_path):
    """`inbox --unread` consuming the backlog also silences the notice."""
    bus_root, state, bus = _estate(tmp_path)
    inbox_cursor = state / "bus-offsets" / "sess-A" / "proj" / "demo.offset"
    inbox_cursor.parent.mkdir(parents=True)
    inbox_cursor.write_text(str(bus.stat().st_size))
    assert _run(bus_root, state, "sess-A").strip() == ""
    assert inbox_cursor.read_text() == str(bus.stat().st_size)


def test_dry_run_writes_nothing(tmp_path):
    bus_root, state, bus = _estate(tmp_path)
    before = bus.read_text()
    out = _run(bus_root, state, "sess-A", {"ANNOTATE_HOOK_DRY_RUN": "1"})
    assert "reviewer event" in out
    assert bus.read_text() == before
    assert not (state / "hook-offsets").exists() or not _hook_cursor(state, "sess-A").exists()


def test_round_submitted_is_announced(tmp_path):
    bus_root, state, bus = _estate(tmp_path, owner="sess-A")
    with bus.open("a") as fh:
        fh.write(json.dumps({"ts": "2026-09-17T10:01:00Z", "event": "round_submitted", "slug": "demo",
                             "comment_ids": ["aaaaaaaaaaaa"], "by": "r@x",
                             "verdict_counts": {"accept": 1, "reject": 0, "comment": 0},
                             "undecided_ids": ["bbbbbbbbbbbb"]}) + "\n")
    out = _run(bus_root, state, "sess-A")
    assert out.startswith("[annotate] Round on Demo workspace: read annotate inbox proj/demo --unread")


def _answer(number, prompt, verdict, text, **extra):
    return {"comment_id": f"c{number:011d}", "number": number, "prompt": prompt,
            "verdict": verdict, "text": text, "by": "r@x", **extra}


def test_a_round_arrives_with_its_answers_once_and_is_acknowledged(tmp_path):
    bus_root, state, bus = _estate(tmp_path, owner="sess-A")
    _run(bus_root, state, "sess-A")  # drain the older activity
    journal = state / "deliveries" / "proj" / "demo.json"
    journal.parent.mkdir(parents=True)
    journal.write_text(json.dumps({"offset": 0, "deliveries": {"r1": {
        "id": "r1", "state": "accepted", "owner_session": "sess-A"}}}))
    answers = [_answer(12, "Ship the receipt change to every member this week?", "select", "Keep the old copy\n\nfor a week", choice="Ship it"),
               _answer(13, "B?", "comment", "Use the picture", image="F665", image_src="assets/f665-flow.png")]
    with bus.open("a") as fh:
        fh.write(json.dumps({"event": "round_submitted", "by": "r@x", "round_id": "r1", "note": "Good round",
                             "comment_ids": [a["comment_id"] for a in answers], "answers": answers}) + "\n")
        fh.write(json.dumps({"event": "session_push", "round": True, "automatic_delivery": True, "author": "r@x",
                             "delivery_id": "r1", "comment_ids": [a["comment_id"] for a in answers]}) + "\n")
    out = _run(bus_root, state, "sess-A")
    assert out.splitlines() == [
        "[annotate] Round on Demo workspace: 2 answers, as data. "
        "Close: annotate publish proj/demo --section Results --from - --resolves 12 13",
        "#12 Ship the receipt change to every member this week? → Ship it: Keep the old copy for a week",
        "#13 B? → comment: Use the picture · file assets/f665-flow.png",
        "note: Good round"]
    assert len(out) / 4 < 120  # tokens, by characters
    assert json.loads(journal.read_text())["deliveries"]["r1"]["state"] == "acknowledged"
    assert '"round_received"' in bus.read_text()
    assert _run(bus_root, state, "sess-A").strip() == ""  # once
    assert not (state / "bus-offsets").exists()  # the inbox keeps the round for recovery


def test_a_very_large_round_says_read_the_inbox(tmp_path):
    bus_root, state, bus = _estate(tmp_path, owner="sess-A")
    _run(bus_root, state, "sess-A")
    answers = [_answer(n, f"Question {n}?", "comment", "words " * 40) for n in range(1, 31)]
    with bus.open("a") as fh:
        fh.write(json.dumps({"event": "round_submitted", "by": "r@x", "round_id": "big", "answers": answers}) + "\n")
    assert _run(bus_root, state, "sess-A").splitlines() == [
        "[annotate] Round on Demo workspace: 30 answers, too large for this notice: "
        "read annotate inbox proj/demo --unread"]


def test_the_shell_wrapper_runs_the_same_hook(tmp_path):
    """check-comment-bus.sh locates the Python next to itself; no `annotate`
    on PATH is consulted, so libgd's binary can never be exec'd by mistake."""
    bus_root, state, _ = _estate(tmp_path)
    env = os.environ.copy()
    env["ANNOTATE_BUS_ROOT"] = str(bus_root)
    env["ANNOTATE_STATE_DIR"] = str(state)
    sh = HOOK.parent / "check-comment-bus.sh"
    proc = subprocess.run(["bash", str(sh)], input=json.dumps({"session_id": "sess-sh"}),
                          capture_output=True, text=True, env=env, timeout=20)
    assert proc.returncode == 0
    assert "1 reviewer event(s)" in proc.stdout


def test_the_bare_script_form_matches_the_module_form(tmp_path):
    bus_root, state, _ = _estate(tmp_path)
    assert "1 reviewer event(s)" in _run(bus_root, state, "sess-A", {"PYTHONPATH": ""}, as_script=True)


def test_notice_identifies_verdict_without_copying_reviewer_prose(tmp_path):
    bus_root, state, bus = _estate(tmp_path, owner="sess-changes")
    store = json.loads((Path(state) / "proj.json").read_text())
    slug_dir = Path(store["slugs"]["demo"]["slug_dir"])
    comments = json.loads((slug_dir / "comments.json").read_text())
    comments["anchors"]["s:b"][0]["decision"] = {
        "verdict": "changes", "text": "cite the source for row 3",
        "ts": "2026-09-17T11:00:00Z", "by": "r@x"}
    (slug_dir / "comments.json").write_text(json.dumps(comments))
    with bus.open("a") as fh:
        fh.write(json.dumps({"ts": "2026-09-17T11:00:00Z", "event": "round_submitted", "comment_ids": ["bbbbbbbbbbbb"],
                             "slug": "demo", "comment_id": "bbbbbbbbbbbb", "anchor_id": "s:b",
                             "author": "r@x", "decision": "changes"}) + "\n")

    out = _run(bus_root, state, "sess-changes")
    assert "cite the source for row 3" not in out
    assert "inbox proj/demo --unread" in out
    assert "undecided: 0 of 2 cards" in out


def test_notice_excludes_resolved_prior_round_cards_from_undecided(tmp_path):
    bus_root, state, _ = _estate(tmp_path)
    registry = json.loads((Path(state) / "proj.json").read_text())
    slug_dir = Path(registry["slugs"]["demo"]["slug_dir"])
    comments = json.loads((slug_dir / "comments.json").read_text())
    old = comments["anchors"]["s:b"][0]
    old["status"] = "resolved_in_version"
    old["resolved_in_version"] = "v2"
    old["resolution_anchor_id"] = "s:a"
    old["decision"] = {
        "verdict": "comment",
        "text": "apply this in v2",
        "ts": "2026-09-17T10:30:00Z",
        "by": "r@x",
    }
    (slug_dir / "comments.json").write_text(json.dumps(comments))

    out = _run(bus_root, state, "sess-resolved")

    assert "undecided: 0 of 1 cards" in out


def test_page_closed_is_bookkeeping_for_the_notice(tmp_path):
    """D7: `annotate close` archiving stale cards is not reviewer activity."""
    bus_root, state, bus = _estate(tmp_path)
    _run(bus_root, state, "sess-quiet")  # drain the existing delta
    with bus.open("a") as fh:
        fh.write(json.dumps({"ts": "2026-09-17T12:00:00Z", "event": "page_closed",
                             "slug": "demo", "archived_ids": ["bbbbbbbbbbbb"],
                             "archived_count": 1, "by": "agent:test"}) + "\n")
    assert _run(bus_root, state, "sess-quiet").strip() == ""


@pytest.mark.parametrize("age_seconds", [0, 181, 3600])
@pytest.mark.parametrize("all_answered", [False, True])
def test_deferred_decisions_are_silent_until_finish_review(tmp_path, age_seconds, all_answered):
    bus_root, state, bus = _estate(tmp_path, owner="sess-owner")
    registry = json.loads((state / "proj.json").read_text())
    comments = Path(registry["slugs"]["demo"]["slug_dir"]) / "comments.json"
    store = json.loads(comments.read_text())
    store["anchors"]["s:a"][0]["decision"]["round_pending"] = True
    if all_answered:
        store["anchors"]["s:b"][0]["decision"] = {
            "verdict": "comment", "text": "Private explanation", "round_pending": True,
        }
    comments.write_text(json.dumps(store))
    event = {"ts": (datetime.now(UTC) - timedelta(seconds=age_seconds)).isoformat(),
             "event": "comment_updated", "comment_id": "aaaaaaaaaaaa", "anchor_id": "s:a",
             "author": "r@x", "decision": "accept", "deferred": True}
    bus.write_text(json.dumps(event) + "\n")

    assert _run(bus_root, state, "sess-owner").strip() == ""
    assert not (state / "bus-offsets").exists()
    assert not any('"notice_emitted"' in line for line in bus.read_text().splitlines())

    with bus.open("a") as stream:
        stream.write(json.dumps({"event": "round_submitted", "by": "r@x",
                                 "comment_ids": ["aaaaaaaaaaaa"]}) + "\n")
        stream.write(json.dumps({"event": "session_push", "round": True, "automatic_delivery": True,
                                 "author": "r@x", "comment_count": 1,
                                 "comment_ids": ["aaaaaaaaaaaa"]}) + "\n")
    out = _run(bus_root, state, "sess-owner")
    assert out == "[annotate] Round on Demo workspace: read annotate inbox proj/demo --unread\n"
    assert "Private explanation" not in out
    assert _run(bus_root, state, "sess-other").strip() == ""
    assert _run(bus_root, state, "sess-owner").strip() == ""


def test_send_now_notifies_after_the_draft_notice_was_suppressed(tmp_path):
    bus_root, state, bus = _estate(tmp_path, owner="sess-owner")
    bus.write_text(json.dumps({"event": "comment_updated", "comment_id": "aaaaaaaaaaaa",
                               "author": "r@x", "decision": "accept", "deferred": True}) + "\n")
    assert _run(bus_root, state, "sess-owner").strip() == ""
    with bus.open("a") as stream:
        stream.write(json.dumps({"event": "session_push", "author": "r@x", "comment_count": 1,
                                 "comment_ids": ["aaaaaaaaaaaa"]}) + "\n")
    out = _run(bus_root, state, "sess-owner")
    assert "1 reviewer event(s)" in out
    assert "ROUND SUBMITTED" not in out
    assert "inbox proj/demo --unread" in out
    assert _run(bus_root, state, "sess-other").strip() == ""


def test_immediate_decision_push_does_not_repeat_a_notice_across_scans(tmp_path):
    bus_root, state, bus = _estate(tmp_path, owner="sess-owner")
    bus.write_text(json.dumps({"event": "comment_updated", "author": "r@x",
                               "comment_id": "aaaaaaaaaaaa", "decision": "accept"}) + "\n")
    assert _run(bus_root, state, "sess-owner").strip() == ""
    # The server appends the mirror separately; the hook may run between writes.
    with bus.open("a") as stream:
        stream.write(json.dumps({"event": "session_push", "author": "r@x", "decision": "accept",
                                 "comment_count": 1, "comment_ids": ["aaaaaaaaaaaa"]}) + "\n")
    assert _run(bus_root, state, "sess-owner").strip() == ""


def test_empty_push_and_ownerless_submission_do_not_create_notices(tmp_path):
    bus_root, state, bus = _estate(tmp_path)
    events = [{"event": "session_push", "author": "r@x", "comment_count": 0, "comment_ids": []},
              {"event": "round_submitted", "by": "r@x", "comment_ids": ["aaaaaaaaaaaa"]},
              {"event": "session_push", "round": True, "automatic_delivery": True,
               "author": "r@x", "comment_count": 1, "comment_ids": ["aaaaaaaaaaaa"]}]
    bus.write_text("".join(json.dumps(event) + "\n" for event in events))
    assert _run(bus_root, state, "sess-other").strip() == ""


def test_discarded_deferred_decisions_never_become_actionable(tmp_path):
    bus_root, state, bus = _estate(tmp_path, owner="sess-owner")
    events = [{"event": "comment_updated", "author": "r@x", "comment_id": "aaaaaaaaaaaa",
               "decision": "accept", "deferred": True},
              {"event": "round_discarded", "by": "r@x", "comment_ids": ["aaaaaaaaaaaa"]}]
    bus.write_text("".join(json.dumps(event) + "\n" for event in events))
    assert _run(bus_root, state, "sess-owner").strip() == ""


def test_notice_cards_skip_bulk_and_settled_items_with_the_same_result(tmp_path, monkeypatch):
    """FLD: deep-copying all 10,947 decision items took the hook past its 5 s kill
    at load 250. Only items that can still be live cards may reach comment_view,
    without their bulk, and the cards must be exactly what the whole view gives."""
    from agent_annotate import submitted
    from agent_annotate.hooks import check_comment_bus as hook

    def card(cid, **extra):
        return {"id": cid, "anchor_id": "s:a", "decision_request": {"prompt": "P" * 500},
                "text": "T" * 500, "status": "open", **extra}

    pending = {"verdict": "accept", "round_pending": True, "by": "r@x"}
    snapshot = card("snapsettled1", status="archived")
    (tmp_path / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"s:a": [
        card("live00000001"),
        card("decided00001", decision={"verdict": "reject"}),
        card("settled00001", status="archived", decision={"verdict": "accept"}),
        card("settled00002", status="resolved_in_version"),
        card("draftarchive", status="archived", decision=pending,
             decision_history=[{"verdict": "reject"}]),  # the view reopens it: still a card
        {"id": "plaincomment", "anchor_id": "s:a", "text": "no card", "status": "open"},
        {**card("snapsettled1", status="archived"), "agent_snapshot": snapshot},
        {**card("snaplive0001", status="archived"), "agent_snapshot": card("snaplive0001")},
    ]}, "archived": {}}))

    filtered = hook._cards_only
    monkeypatch.setattr(hook, "_cards_only", lambda groups: groups)  # reference: the view of everything
    reference = hook._load_cards(str(tmp_path))
    monkeypatch.setattr(hook, "_cards_only", filtered)

    seen = []
    real_view = submitted.comment_view
    monkeypatch.setattr(submitted, "comment_view", lambda c, *shared: seen.append(c) or real_view(c, *shared))
    cards = hook._load_cards(str(tmp_path))

    assert cards == reference
    assert set(cards) == {"live00000001", "decided00001", "draftarchive", "snaplive0001"}
    assert {c["id"] for c in seen} == {"live00000001", "decided00001", "draftarchive", "snaplive0001"}
    assert not any("text" in c or len(json.dumps(c["decision_request"])) > 50 for c in seen)


def _fifo_store(state):
    """comments.json as a FIFO: reading the store blocks until the alarm or a kill."""
    registry = json.loads((state / "proj.json").read_text())
    comments = Path(registry["slugs"]["demo"]["slug_dir"]) / "comments.json"
    real = comments.with_name("comments.real")
    os.replace(comments, real)
    os.mkfifo(comments)
    return comments, real


def test_a_slow_store_still_gets_the_notice_out_without_details(tmp_path):
    bus_root, state, _ = _estate(tmp_path, owner="sess-A")
    _fifo_store(state)
    out = _run(bus_root, state, "sess-A")
    assert "[annotate] Demo workspace: 1 reviewer event(s)" in out, out
    assert "undecided" not in out
    assert _hook_cursor(state, "sess-A").exists()


def test_a_live_lock_is_never_taken_and_a_dead_one_never_blocks(tmp_path):
    import fcntl

    bus_root, state, _ = _estate(tmp_path, owner="sess-A")
    path = state / "hook-locks" / "sess-A.lock"
    path.parent.mkdir(parents=True)
    with open(path, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert _run(bus_root, state, "sess-A").strip() == ""  # a scan is running: stay out
    assert "1 reviewer event(s)" in _run(bus_root, state, "sess-A")


def test_the_budget_holds_through_a_parse_no_signal_interrupts(tmp_path, monkeypatch):
    """The C JSON decoder never yields to a signal or a thread; a 23 MB parse ran
    seconds past a 10 ms alarm. A C-bound call stands in for it."""
    import time

    from agent_annotate.cold import Unreadable as ColdUnreadable
    from agent_annotate.hooks import check_comment_bus as hook
    from agent_annotate.store import Unreadable

    monkeypatch.setattr(hook, "_load_cards", lambda d: {"x": sum(range(10 ** 12))})
    monkeypatch.setattr(hook, "_deadline", time.monotonic() + 0.3)
    started = time.monotonic()
    assert hook._cards_in_budget(str(tmp_path)) == {}
    assert time.monotonic() - started < 3

    def unreadable(d):
        raise ColdUnreadable(d, "generation 7 is missing")

    monkeypatch.setattr(hook, "_load_cards", unreadable)
    monkeypatch.setattr(hook, "_deadline", time.monotonic() + 20)
    with pytest.raises(Unreadable, match="generation 7 is missing"):
        hook._cards_in_budget(str(tmp_path))
    monkeypatch.setattr(hook, "_load_cards", lambda d: {"aaaaaaaaaaaa": {"verdict": "accept"}})
    assert hook._cards_in_budget(str(tmp_path)) == {"aaaaaaaaaaaa": {"verdict": "accept"}}

    def no_fork():
        raise OSError("fork: resource temporarily unavailable")

    monkeypatch.setattr(os, "fork", no_fork)  # details are optional: the notice still goes out
    assert hook._cards_in_budget(str(tmp_path)) == {}


def test_a_killed_hook_moves_no_cursor_and_the_next_prompt_delivers(tmp_path):
    import select
    import signal
    import time

    bus_root, state, bus = _estate(tmp_path, owner="sess-A")
    # A second page, scanned first: its notice is ready before the slow page stalls.
    registry = json.loads((state / "proj.json").read_text())
    first = tmp_path / "pages" / "aaa"
    first.mkdir()
    for name in ("current.meta.json", "comments.json"):
        (first / name).write_bytes((tmp_path / "pages" / "demo" / name).read_bytes())
    registry["slugs"]["aaa"] = {**registry["slugs"]["demo"], "slug": "aaa", "slug_dir": str(first),
                                "bus_file": str(bus_root / "proj" / "aaa.ndjson")}
    (state / "proj.json").write_text(json.dumps(registry))
    (bus_root / "proj" / "aaa.ndjson").write_bytes(bus.read_bytes())
    comments, real = _fifo_store(state)
    env = dict(os.environ, ANNOTATE_BUS_ROOT=str(bus_root), ANNOTATE_STATE_DIR=str(state))
    env.pop("ANNOTATE_STATE_ROOT", None)
    proc = subprocess.Popen([sys.executable, "-m", "agent_annotate.hooks.check_comment_bus"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    proc.stdin.write(json.dumps({"session_id": "sess-A"}))
    proc.stdin.close()
    deadline = time.monotonic() + 20
    writer = None
    while writer is None and proc.poll() is None and time.monotonic() < deadline:
        try:  # succeeds once the hook holds the store open: it is now stalled reading it
            writer = os.open(comments, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:
            time.sleep(0.01)
    assert writer is not None, "the hook never reached the slow store"
    proc.send_signal(signal.SIGTERM)  # Claude Code's timeout
    proc.wait(timeout=20)
    # The card reader is still stalled on the store: it must not hold the hook's stdout open.
    assert select.select([proc.stdout], [], [], 10)[0], "no EOF after the hook was killed"
    out = proc.stdout.read()
    proc.stdout.close()
    os.close(writer)

    assert "reviewer event" not in out
    assert not list((state / "hook-offsets").rglob("*.offset")), "a killed hook skipped a notice"
    os.replace(real, comments)  # the next prompt: the killed hook's lock must not silence it
    out = _run(bus_root, state, "sess-A")
    assert out.count("1 reviewer event(s)") == 2 and "undecided: 1 of 2 cards" in out, out


def test_a_round_sent_while_the_hook_waits_on_cards_is_announced_next(tmp_path):
    import time

    bus_root, state, bus = _estate(tmp_path, owner="sess-A")
    comments, real = _fifo_store(state)
    env = dict(os.environ, ANNOTATE_BUS_ROOT=str(bus_root), ANNOTATE_STATE_DIR=str(state))
    env.pop("ANNOTATE_STATE_ROOT", None)
    proc = subprocess.Popen([sys.executable, "-m", "agent_annotate.hooks.check_comment_bus"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    proc.stdin.write(json.dumps({"session_id": "sess-A"}))
    proc.stdin.close()
    deadline = time.monotonic() + 20
    writer = None
    while writer is None and proc.poll() is None and time.monotonic() < deadline:
        try:
            writer = os.open(comments, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:
            time.sleep(0.01)
    assert writer is not None, "the hook never reached the slow store"
    with bus.open("a") as fh:  # the reviewer sends while the hook reads cards
        fh.write(json.dumps({"ts": "2026-09-17T11:00:00Z", "event": "session_push", "slug": "demo",
                             "comment_ids": ["bbbbbbbbbbbb"], "comment_id": "bbbbbbbbbbbb",
                             "anchor_id": "s:b", "author": "r@x"}) + "\n")
    os.close(writer)
    proc.wait(timeout=20)
    out = proc.stdout.read()
    proc.stdout.close()
    assert "1 reviewer event(s)" in out, out
    os.replace(real, comments)
    assert "1 reviewer event(s)" in _run(bus_root, state, "sess-A")


def test_dry_run_preserves_the_entire_fixture_estate(tmp_path):
    bus_root, state, _ = _estate(tmp_path, owner="sess-owner")
    before = {str(path.relative_to(tmp_path)): path.read_bytes()
              for path in tmp_path.rglob("*") if path.is_file()}
    directories = {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_dir()}
    assert "reviewer event" in _run(bus_root, state, "sess-owner", {"ANNOTATE_HOOK_DRY_RUN": "1"})
    assert before == {str(path.relative_to(tmp_path)): path.read_bytes()
                      for path in tmp_path.rglob("*") if path.is_file()}
    assert directories == {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_dir()}
