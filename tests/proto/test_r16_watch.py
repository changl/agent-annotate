"""r16 track (his 2026-12-01c): Keeping an eye on. The agent's ```watch fence and this reader, the 5-row cap, New until he opens
a row, the stale line, Done once then History, and his mark reaching the round. Browser tests drive system Chrome over the
sandboxed fixture (r16_watch_fixture.py); skipped without Chrome."""

import json
import os
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent_annotate.proto_data import watch

HERE = Path(__file__).parent
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = Path(MAC_CHROME if Path(MAC_CHROME).exists() else shutil.which("google-chrome") or MAC_CHROME)  # the Ubuntu runner has google-chrome
sys.path.insert(0, str(HERE))
NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)

FENCE = """```watch
Android open testing
status: Waiting on you
card: #39340
Dec 1: Open testing still serves build 93.
  Build 104 goes to Google after your answer.
Nov 17: Google rejected build 103 for open testing.
next: your answer on #39340
done when: Google approves build 104.
```"""


def page(tmp_path, *fences):
    (tmp_path / "source").mkdir(exist_ok=True)
    (tmp_path / "current.meta.json").write_text(json.dumps({"ui": "proto", "current": "v2"}))
    (tmp_path / "source" / "v2.md").write_text("# Page\n\nSome words.\n\n" + "\n\n".join(fences))
    return tmp_path


def fence(title, status="On track", day="Nov 30", text="moving"):
    return f"```watch\n{title}\nstatus: {status}\n{day}: {text}\nnext: the next step\n```"


def test_the_fence_is_read_into_a_row(tmp_path):
    r = watch.build(page(tmp_path, FENCE), NOW)["rows"][0]
    assert (r["title"], r["status"], r["tone"], r["key"], r["n"]) == ("Android open testing", "Waiting on you", "you", "n:39340", 39340)
    assert r["latest"] == {"d": "Dec 1", "iso": "2026-12-01", "t": "Open testing still serves build 93. Build 104 goes to Google after your answer."}
    assert [u["d"] for u in r["older"]] == ["Nov 17"] and r["next"] == "your answer on #39340"
    assert r["done_when"] == "Google approves build 104." and r["new"] and not r["stale"] and not r["done"]
    # a year-end date read in January is last year's; an ISO date is taken as it is; an unknown status is No one on it
    assert watch.parse("T\nDec 30: x", datetime(2027, 1, 2).date())["updates"][0]["iso"] == "2026-12-30"
    assert watch.parse("T\n2026-11-03: x\nstatus: maybe", NOW.date())["updates"][0]["d"] == "Nov 3"
    assert watch.parse("T\nstatus: maybe", NOW.date())["tone"] == "none"


def test_no_fence_and_no_mark_is_no_list(tmp_path):
    assert watch.build(page(tmp_path), NOW)["rows"] == []
    assert watch.build(tmp_path / "missing", NOW)["rows"] == []


def test_at_most_five_rows_and_a_sixth_mark_must_drop_one(tmp_path):
    page(tmp_path, *[fence(f"Thing {i}") for i in range(7)])
    got = watch.build(tmp_path, NOW)
    assert len(got["rows"]) == 5 and got["over"] == 2
    page(tmp_path, *[fence(f"Thing {i}") for i in range(5)])
    with pytest.raises(OverflowError):
        watch.save(tmp_path, [{"op": "mark", "key": "n:1", "n": 1, "title": "A sixth"}], NOW)
    assert not (tmp_path / watch.FILE).exists()  # refused: nothing written
    watch.save(tmp_path, [{"op": "stop", "key": "t:thing-0", "title": "Thing 0"}, {"op": "mark", "key": "n:1", "n": 1, "title": "A sixth"}], NOW)
    rows = watch.build(tmp_path, NOW)["rows"]
    assert [r["title"] for r in rows] == ["Thing 1", "Thing 2", "Thing 3", "Thing 4", "A sixth"]


def test_new_stays_until_he_opens_the_row_and_comes_back_with_the_next_update(tmp_path):
    page(tmp_path, FENCE)
    r = watch.build(tmp_path, NOW)["rows"][0]
    watch.save(tmp_path, [{"op": "seen", "key": r["key"], "sig": r["sig"]}], NOW)
    assert not watch.build(tmp_path, NOW)["rows"][0]["new"]
    page(tmp_path, FENCE.replace("Dec 1: Open testing still serves build 93.", "Dec 2: Build 104 went to Google.\nDec 1: x"))
    assert watch.build(tmp_path, NOW)["rows"][0]["new"]


def test_two_weeks_with_no_change_says_how_long(tmp_path):
    page(tmp_path, fence("Store", "Blocked", "Oct 31"), fence("Fresh", day="Nov 18"), fence("Ended", "Done", "Oct 1"))
    rows = {r["title"]: r for r in watch.build(tmp_path, NOW)["rows"]}
    assert rows["Store"]["stale"] == 4 and rows["Fresh"]["stale"] == 0 and rows["Ended"]["stale"] == 0  # 13 days; done is never stale


def test_done_shows_once_then_moves_to_history(tmp_path):
    page(tmp_path, fence("Open testing", "Done", "Dec 3", "Google approved build 104."))
    got = watch.build(tmp_path, NOW)
    r = got["rows"][0]
    assert r["done"] and r["status"] == "Done" and got["history"] == [] and got["active"] == 0
    watch.save(tmp_path, [{"op": "shown", "key": r["key"], "sig": r["sig"]}], NOW)
    got = watch.build(tmp_path, NOW)
    assert got["rows"] == [] and got["history"][0]["latest"]["t"] == "Google approved build 104."


def test_his_mark_and_stop_queue_for_the_round_until_sent(tmp_path):
    page(tmp_path, FENCE)
    watch.save(tmp_path, [{"op": "mark", "key": "n:39299", "n": 39299, "title": "Merge the sign-in slow-down?"}], NOW)
    got = watch.build(tmp_path, NOW)
    assert got["queue"] == [{"key": "n:39299", "kind": "mark", "title": "Merge the sign-in slow-down?", "n": 39299}]
    mine = got["rows"][-1]
    assert mine["mine"] and not mine["new"] and mine["status"] == "No one on it" and "next Send" in mine["next"]
    watch.save(tmp_path, [{"op": "sent", "key": ["n:39299"]}], NOW)
    assert watch.build(tmp_path, NOW)["queue"] == []
    watch.save(tmp_path, [{"op": "stop", "key": "n:39340", "title": "Android open testing"}], NOW)
    got = watch.build(tmp_path, NOW)
    assert [r["title"] for r in got["rows"]] == ["Merge the sign-in slow-down?"] and got["queue"][0]["kind"] == "stop"
    # an unsent mark stopped again was never told: it just goes
    watch.save(tmp_path, [{"op": "mark", "key": "n:1", "n": 1, "title": "x"}, {"op": "stop", "key": "n:1"}], NOW)
    assert "n:1" not in json.loads((tmp_path / watch.FILE).read_text())["marks"]
    with pytest.raises(ValueError):
        watch.save(tmp_path, [{"op": "explode", "key": "x"}], NOW)


def test_the_agent_syntax_stays_small():
    words = len(watch.GUIDE.split())
    assert words <= 60, words
    src = (HERE.parent.parent / "src/agent_annotate/sync_server.py").read_text()
    assert 'if route_path == "/proto/watch" and self._is_proto():' in src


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
    assert "No change in 4 weeks." in first["stale"] and first["menu"] == 10


def test_more_opens_the_row_and_new_clears_after_a_reload(track):
    out = track[0]
    assert out["opened"]["doneWhen"].startswith("Done when:") and out["opened"]["stop"] and out["opened"]["older"] == 2
    assert out["reload"]["new"] == [False, False, True]


def test_his_mark_shows_and_reaches_the_round(track):
    out, rounds, pg = track
    assert out["marked"]["titles"][-1] == "Merge the sign-in slow-down?" and out["marked"]["menu"] == "Stop keeping an eye on it"
    assert "Keep an eye on: Q 39299 · Merge the sign-in slow-down?" in out["sheet"]
    assert any("Keep an eye on: Q 39299 · Merge the sign-in slow-down?" in (r.get("note") or "") for r in rounds), rounds
    # sent: not in the next round again. Left: the mark made after that Send; the dropped fifth was never sent, so it just went
    assert [x["key"] for x in watch.build(pg)["queue"]] == ["n:39019"]


def test_a_sixth_asks_which_one_to_drop(track):
    out = track[0]
    assert out["ask"]["buttons"] == 5 and out["ask"]["after"] == 5
    assert "Build the sign-in slow-down as planned?" not in out["ask"]["titles"] and out["ask"]["titles"][-1].startswith("Let server requests reuse")


def test_phone_shows_title_and_status_and_the_update_only_while_new(track):
    ph = track[0]["phone"]
    assert ph["scrollW"] <= ph["clientW"] == 390 and ph["updates"] == [True, False, True], ph
