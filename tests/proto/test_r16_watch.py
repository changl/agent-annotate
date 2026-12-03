"""r16 track (his 2026-12-01c) on main's Milestones since P4: the box at the top of Running draws milestones.py's rows from
api/board, New until he opens a row, the stale line, his mark (⋯ › Track as a milestone) reaching the round in classic's
words, and a sixth asking which to stop. The rules themselves are main's (tests/test_milestones.py, run on a flagged page in
test_p4_one_version.py). Browser tests drive system Chrome over the sandboxed fixture (r16_watch_fixture.py); skipped without
Chrome."""

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from agent_annotate import milestones

HERE = Path(__file__).parent
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = Path(MAC_CHROME if Path(MAC_CHROME).exists() else shutil.which("google-chrome") or MAC_CHROME)  # the Ubuntu runner has google-chrome
sys.path.insert(0, str(HERE))


def _port():
    for p in range(18740, 18800):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    pytest.skip("no free port in 18740-18799")


@pytest.fixture(scope="module")
def track(tmp_path_factory):
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from r16_serve import start, still_running
    from r16_watch_fixture import make
    box = tmp_path_factory.mktemp("r16track")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ANNOTATE_PROTO_ROOT", str(box))
        pg = make(box)
        from milestone_beads import install
        install(pg.parent)  # the mock's board, so rows draw progress (r19/#184 row parts)
        mp.setenv("ANNOTATE_BD", str(pg.parent / "bd"))
        still_running(mp.setattr)
        httpd = start(pg, _port(), box)
        base = "http://127.0.0.1:%d/" % httpd.server_address[1]
        out = json.loads(subprocess.run(env={**os.environ, "CHROME": str(CHROME)}, args=["node", str(HERE / "r16_watch_browser.mjs"), base, "check"], capture_output=True,
                                        text=True, timeout=300).stdout.strip().splitlines()[-1])
        rounds = [json.loads(x) for x in (pg / "rounds.ndjson").read_text().splitlines() if x.strip()] if (pg / "rounds.ndjson").exists() else []
        yield out, rounds, pg
        httpd.shutdown()
        httpd.server_close()


def test_the_list_sits_at_the_top_of_running_with_new_bars(track):
    out = track[0]
    assert "error" not in out, out.get("error")
    first = out["first"]
    assert not first["inNy"]  # r18 (his #182): Needs you holds only questions
    assert first["above"] and first["titles"] == ["Android open testing", "Store release requirements, iPhone and Android",
                                                 "Why UAT runs on merges that change nothing it checks"]
    assert first["status"] == ["Waiting on you", "Blocked", "No one on it"] and first["new"] == [True, False, True]
    assert "No change in 4 weeks." in first["stale"] and first["menu"] == 10 and first["heading"] == "Milestones"


def test_more_opens_the_row_and_new_clears_after_a_reload(track):
    out = track[0]
    assert out["opened"]["doneWhen"].startswith("Done when:") and out["opened"]["stop"] and out["opened"]["older"] == 2
    assert out["reload"]["new"] == [False, False, True]


def test_his_mark_shows_and_reaches_the_round_in_classics_words(track):
    out, rounds, pg = track
    assert out["marked"]["titles"][-1] == "#39299 Merge the sign-in slow-down?" and out["marked"]["menu"] == "Stop tracking as a milestone"
    assert "Track as a milestone: #39299 Merge the sign-in slow-down?" in out["sheet"]
    assert any("Track as a milestone: #39299 Merge the sign-in slow-down?" in json.dumps(r, ensure_ascii=False) for r in rounds), rounds
    # on the server, where classic reads them: the sent mark, and the one made after that Send (the dropped one never went)
    assert [m["card"] for m in milestones._read(pg)["marks"]] == ["c39299", "c39019"]


def test_a_sixth_asks_which_one_to_stop(track):
    out = track[0]
    assert out["ask"]["buttons"] == 5 and out["ask"]["after"] == 5
    assert not any("Build the sign-in slow-down as planned?" in t for t in out["ask"]["titles"])
    assert out["ask"]["titles"][-1].startswith("#39019 Let server requests reuse")


def test_rows_draw_classics_parts_from_the_board(track):
    # r19/#184, as classic draws them: a bar counted from the board, and an opened row's unfinished beads, done count and board link
    parts = track[0]["parts"]
    assert parts["bars"][:3] == ["1 task", "3/6", "1 task"] and parts["segs"] == 6, parts
    assert parts["kids"] == ["FLD-hwkj.4", "FLD-hwkj.5", "FLD-hwkj.6"] and parts["done"] == "3 done ›" and parts["board"], parts


def test_phone_shows_title_and_status_and_the_update_only_while_new(track):
    ph = track[0]["phone"]
    assert ph["scrollW"] <= ph["clientW"] == 390 and ph["updates"] == [True, False, True], ph
