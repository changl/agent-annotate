"""Round 20: Milestones, at most five tracked beads with progress read from the board (milestones.py)."""

import json
import threading
from datetime import timedelta

import pytest
from milestone_beads import NOW, beads, install
from test_attach import _raw
from test_decision_api import server  # noqa: F401

from agent_annotate import board as board_module
from agent_annotate import cli, milestones
from agent_annotate.project_state import save_project

BOARD = {"url": "https://board.example.test/p/fld", "project": "fld", "label": "Beads", "prefix": "FLD"}


def _beads(ids):
    rows = beads()
    return {i: {"status": next(r for r in rows if r["id"] == i)["status"], "title": i,
                "kids": [r for r in rows if r.get("parent") == i]} for i in ids}


def _add(d, bead, title="A milestone", status="Moving", **kw):
    return milestones.track(d, bead, title=title, status=status, now=kw.pop("now", NOW), **kw)


def test_status_words_say_who_moves_next():
    for word in ("Moving", "Waiting on you", "At risk", "Blocked", "No one on it", "Done"):
        assert milestones.status_word(word.lower()) == word
    assert milestones.status_word("waiting on  Google") == "Waiting on Google"
    assert milestones.tone("Waiting on Google") == "wait" and milestones.tone("Waiting on you") == "you"
    for bad in ("On track", "Waiting on", "In progress"):
        with pytest.raises(ValueError, match="status must be one of"):
            milestones.status_word(bad)


def test_the_agent_writes_about_35_words_and_the_limits_say_why(tmp_path):
    with pytest.raises(ValueError, match="not a milestone yet"):
        milestones.track(tmp_path, "FLD-0d1", update="news")
    row = _add(tmp_path, "FLD-0d1", "UAT test system", "At risk",
               update="Every staging run since Nov 26 stops before the product checks: 202 of 207 rows blocked.",
               next_step="fix the three tool faults, then one full staging run",
               done_when="a full staging run passes its product checks, with proof.")
    assert row["status"] == "At risk" and row["next"].startswith("fix") and len(row["updates"]) == 1
    with pytest.raises(ValueError, match="21 words; at most 20"):
        milestones.track(tmp_path, "FLD-0d1", update=" ".join(["word"] * 21))
    with pytest.raises(ValueError, match="13 words; at most 12"):
        milestones.track(tmp_path, "FLD-0d1", next_step=" ".join(["word"] * 13))
    with pytest.raises(ValueError, match="Done needs its proof"):
        milestones.track(tmp_path, "FLD-0d1", status="Done")
    with pytest.raises(ValueError, match="--target must be a date"):
        milestones.track(tmp_path, "FLD-0d1", target="Friday")
    assert milestones.track(tmp_path, "FLD-0d1", target="2026-12-04")["target"] == "2026-12-04"
    assert "target" not in milestones.track(tmp_path, "FLD-0d1", target="none")
    with pytest.raises(ValueError, match="not a bead id"):
        milestones.track(tmp_path, "not an id", title="x", status="Moving")


def test_at_most_five_and_a_sixth_is_refused_until_one_stops(tmp_path):
    for i in range(5):
        _add(tmp_path, f"FLD-{i}a")
    with pytest.raises(ValueError, match="at most 5 milestones"):
        _add(tmp_path, "FLD-6a")
    # Done ones do not count; a stop makes room.
    milestones.track(tmp_path, "FLD-0a", status="Done", update="Shipped: build 104 is live.")
    _add(tmp_path, "FLD-6a")
    assert milestones.stop(tmp_path, "FLD-1a") and not milestones.stop(tmp_path, "FLD-1a")
    # His marks count too; tracking a marked card settles its mark.
    milestones.review(tmp_path, [{"op": "mark", "card": "q-12", "n": 12, "title": "When do we release?"}])
    with pytest.raises(ValueError, match="at most 5"):
        _add(tmp_path, "FLD-7a")
    _add(tmp_path, "FLD-7a", card=12)
    assert milestones._read(tmp_path)["marks"] == []
    # A mark answered by a milestone already tracked is settled by an update.
    milestones.review(tmp_path, [{"op": "stop", "bead": "FLD-7a"}, {"op": "mark", "card": "q-14", "n": 14, "title": "Ship?"}])
    milestones.track(tmp_path, "FLD-6a", update="covers card 14 too", card=14)
    assert milestones._read(tmp_path)["marks"] == []


def test_his_marks_stops_and_opened_rows(tmp_path):
    for i in range(4):
        _add(tmp_path, f"FLD-{i}a", update="news")
    ops = [{"op": "mark", "card": "q-12", "n": 12, "title": "When do we release?"}]
    milestones.review(tmp_path, ops)
    with pytest.raises(OverflowError, match="at most 5"):  # a sixth asks which one to drop
        milestones.review(tmp_path, [{"op": "mark", "card": "q-13", "n": 13, "title": "Rename?"}])
    milestones.review(tmp_path, [{"op": "stop", "bead": "FLD-2a"}, {"op": "mark", "card": "q-13", "n": 13, "title": "Rename?"}])
    got = milestones.payload(tmp_path, None, NOW)
    assert [r["bead"] for r in got["rows"]] == ["FLD-0a", "FLD-1a", "FLD-3a"]
    assert [m["n"] for m in got["marks"]] == [12, 13]
    milestones.review(tmp_path, [{"op": "unmark", "card": "q-13"}])
    assert [m["n"] for m in milestones.payload(tmp_path, None, NOW)["marks"]] == [12]
    # New until opened; a new update is New again.
    assert milestones.payload(tmp_path, None, NOW)["rows"][0]["new"]
    milestones.review(tmp_path, [{"op": "seen", "bead": "FLD-0a"}])
    assert not milestones.payload(tmp_path, None, NOW)["rows"][0]["new"]
    milestones.track(tmp_path, "FLD-0a", update="more news", now=NOW + timedelta(hours=1))
    assert milestones.payload(tmp_path, None, NOW)["rows"][0]["new"]
    with pytest.raises(LookupError):
        milestones.review(tmp_path, [{"op": "stop", "bead": "FLD-2a"}])
    for bad in ([], [{"op": "drop"}], [{"op": "mark"}], "mark"):
        with pytest.raises(ValueError):
            milestones.review(tmp_path, bad)


def test_done_shows_once_then_history_and_silence_shows(tmp_path):
    _add(tmp_path, "FLD-0a", update="news", now=NOW - timedelta(days=30))
    _add(tmp_path, "FLD-1a", update="news", now=NOW - timedelta(days=13))
    rows = milestones.payload(tmp_path, None, NOW)["rows"]
    assert [r["stale"] for r in rows] == [4, 0]  # "No change in 4 weeks" from two weeks on
    milestones.track(tmp_path, "FLD-1a", status="Done", update="Google approved build 104.", now=NOW)
    got = milestones.payload(tmp_path, None, NOW)
    assert [r["bead"] for r in got["done"]] == ["FLD-1a"] and got["done"][0]["stale"] == 0 and not got["history"]
    milestones.review(tmp_path, [{"op": "shown", "bead": "FLD-1a"}])
    got = milestones.payload(tmp_path, None, NOW)
    assert not got["done"] and [r["bead"] for r in got["history"]] == ["FLD-1a"]
    assert milestones.payload(tmp_path / "none", None, NOW) is None


def test_progress_is_counted_from_the_children(tmp_path):
    got = _beads(["FLD-26f6j", "FLD-hwkj", "FLD-1aiv", "FLD-0d1"])
    one = milestones.progress(got["FLD-26f6j"], "FLD-26f6j", NOW)
    assert one["n"] == 1 and one["counts"]["blocked"] == 1 and one["burn"] is None
    six = milestones.progress(got["FLD-hwkj"], "FLD-hwkj", NOW)
    assert six["n"] == 6 and six["counts"] == {"done": 3, "active": 0, "blocked": 2, "open": 1, "parked": 0}
    assert [k["kind"] for k in six["left"]] == ["blocked", "blocked", "open"] and six["burn"] is None
    assert six["left"][0]["title"] == "Play Console forms"
    big = milestones.progress(got["FLD-0d1"], "FLD-0d1", NOW)
    assert (big["n"], big["counts"]["done"], len(big["left"]), big["more"]) == (140, 138, 2, 0)
    burn = big["burn"]
    assert burn["from"] == "2026-10-19" and len(burn["points"]) == 17
    assert burn["points"][0][1] == 49 and burn["points"][-1] == [1, 140, 138]
    assert all(a[1] <= b[1] and a[2] <= b[2] for a, b in zip(burn["points"], burn["points"][1:]))
    many = milestones.progress(got["FLD-1aiv"], "FLD-1aiv", NOW)
    assert many["n"] == 17 and len(many["left"]) == 7 and many["burn"]


def test_a_group_is_the_boards_own_parent_epic(tmp_path):
    _add(tmp_path, "FLD-27d", "Cut over to the real store")
    _add(tmp_path, "FLD-27d.3", "Test purchase")
    _add(tmp_path, "FLD-0d1", "UAT test system")
    rows = milestones.payload(tmp_path, _beads(["FLD-27d", "FLD-27d.3", "FLD-0d1"]), NOW)["rows"]
    assert {r["bead"]: r["parent"] for r in rows} == {"FLD-27d": None, "FLD-27d.3": "FLD-27d", "FLD-0d1": None}
    assert rows[0]["progress"]["counts"]["parked"] == 1


def test_board_reads_children_with_bd_in_the_background(tmp_path, monkeypatch):
    install(tmp_path, monkeypatch)
    info = dict(BOARD, dir=str(tmp_path))
    got = board_module.read_beads(info, ["FLD-hwkj", "FLD-nope"])
    assert list(got) == ["FLD-hwkj"] and len(got["FLD-hwkj"]["kids"]) == 6
    assert set(got["FLD-hwkj"]["kids"][0]) == {"id", "title", "status", "created_at", "closed_at"}
    release, calls = threading.Event(), []

    def slow(board, ids):
        calls.append(ids)
        release.wait(5)
        return {"FLD-0d1": {"status": "open", "kids": []}}
    monkeypatch.setattr(board_module, "read_beads", slow)
    monkeypatch.setattr(board_module, "_cache", {})
    monkeypatch.setattr(board_module, "_refreshing", set())
    assert board_module.bead_progress(info, ["FLD-0d1"]) is None  # never waits
    assert board_module.bead_progress(info, ["FLD-0d1"]) is None and len(calls) == 1
    release.set()
    for _ in range(50):
        if board_module.bead_progress(info, ["FLD-0d1"]):
            break
        threading.Event().wait(0.05)
    assert board_module.bead_progress(info, ["FLD-0d1"]) == {"FLD-0d1": {"status": "open", "kids": []}}


def test_the_board_poll_carries_milestones_and_only_the_reviewer_writes(server, monkeypatch):  # noqa: F811
    httpd, slug_dir, _ = server
    install(slug_dir.parent, monkeypatch)
    monkeypatch.setattr(board_module, "_cache", {})
    save_project(slug_dir, {"modules": [], "board": dict(BOARD, dir=str(slug_dir.parent))})
    status, body, _ = _raw(httpd, "GET", "/api/board")
    assert status == 200 and "milestones" not in body  # none tracked: the payload is as before
    _add(slug_dir, "FLD-hwkj", "Store release, Android", "Blocked", update="43 Play requirements: 4 ready, 19 gaps.")
    for _ in range(60):
        status, body, _ = _raw(httpd, "GET", "/api/board")
        if body["milestones"]["rows"][0]["progress"]:
            break
        threading.Event().wait(0.1)
    row = body["milestones"]["rows"][0]
    assert row["progress"]["counts"]["done"] == 3 and row["tone"] == "blocked" and row["new"]
    assert _raw(httpd, "POST", "/api/milestones", json.dumps({"ops": [{"op": "seen", "bead": "FLD-hwkj"}]}).encode(),
                author="agent:test")[0] == 403
    ok = _raw(httpd, "POST", "/api/milestones", json.dumps({"ops": [{"op": "seen", "bead": "FLD-hwkj"}]}).encode())
    assert ok[0] == 200 and not _raw(httpd, "GET", "/api/board")[1]["milestones"]["rows"][0]["new"]
    for i in range(4):
        _add(slug_dir, f"FLD-{i}x")
    full = _raw(httpd, "POST", "/api/milestones", json.dumps({"ops": [{"op": "mark", "card": "q-1", "n": 1, "title": "x"}]}).encode())
    assert full[0] == 409 and "at most 5" in full[1]["error"]
    gone = _raw(httpd, "POST", "/api/milestones", json.dumps({"ops": [{"op": "stop", "bead": "FLD-404"}]}).encode())
    assert gone[0] == 404


def test_the_cli_adds_updates_lists_and_stops(tmp_path, monkeypatch, capsys):
    install(tmp_path, monkeypatch)
    page = tmp_path / "page"
    page.mkdir()
    record = {"slug_dir": str(page)}
    monkeypatch.setattr(cli, "_resolve_slug", lambda slug, project=None: ("p", slug, record))
    monkeypatch.setattr(cli, "_moved_page", lambda d: False)
    def run(*a):
        args = cli.build_parser().parse_args(["milestone", "page", *a])
        return args.func(args)
    assert run("FLD-0d1", "--title", "UAT test system", "--status", "At risk") == 2
    assert "no board" in capsys.readouterr().err
    save_project(page, {"modules": [], "board": dict(BOARD, dir=str(tmp_path))})
    assert run("FLD-0d1", "--title", "UAT test system", "--status", "At risk", "--update", "Runs stop early.",
               "--next", "fix the tool faults", "--done-when", "a full run passes", "--target", "2026-12-20") == 0
    assert "milestone FLD-0d1: At risk" in capsys.readouterr().out
    assert run("FLD-nope", "--title", "x", "--status", "Moving") == 2
    assert "is not on the fld board" in capsys.readouterr().err
    assert run("RBX-1", "--title", "x", "--status", "Moving") == 2
    assert "ids start FLD-" in capsys.readouterr().err
    assert run() == 0 and "FLD-0d1  At risk  UAT test system" in capsys.readouterr().out
    # His marks waiting for a bead show after an add, with the flag that settles them.
    milestones.review(page, [{"op": "mark", "card": "q-12", "n": 12, "title": "When do we release?"}])
    assert run("FLD-hwkj", "--title", "Store release, Android", "--status", "Blocked") == 0
    assert "marked #12 When do we release?: track its bead with --card 12" in capsys.readouterr().out
    assert run("FLD-hwkj", "--card", "12") == 0 and "marked" not in capsys.readouterr().out
    assert run("FLD-hwkj", "--stop") == 0
    assert run("FLD-0d1", "--stop") == 0 and "stopped" in capsys.readouterr().out
    assert run() == 0 and "no milestones" in capsys.readouterr().out
