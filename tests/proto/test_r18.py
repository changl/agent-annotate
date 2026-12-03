"""r18 (his 2026-12-02 answers on v35): always grouped by work (#177), one quiet bar that tells each card from the next (#177),
Keeping an eye on at the top of Running with a New mark on its tab (#182), and bead pills that link to the board (#182).
Browser tests drive system Chrome over the sandboxed fixture (r18_fixture.py); skipped without Chrome."""

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from agent_annotate.proto_data import bead_links, questions, watch

HERE = Path(__file__).parent
WEB = HERE.parent.parent / "src/agent_annotate/web/proto"
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = Path(MAC_CHROME if Path(MAC_CHROME).exists() else shutil.which("google-chrome") or MAC_CHROME)  # the Ubuntu runner has google-chrome
sys.path.insert(0, str(HERE))
BOARD = "https://board.example.test/p/fld"


def test_board_ids_match_the_main_page_rule(tmp_path):
    rx = bead_links.pattern("FLD")
    assert bead_links.linked(rx, "FLD-1aiv.6 and FLD-x25.1, again FLD-1aiv.6") == ["FLD-1aiv.6", "FLD-x25.1"]
    # not part of a longer word or path, not upper case after the prefix, not another board's
    assert bead_links.linked(rx, "xFLD-abc s:FLD-abc-x FLD-ABC agent-annotate-w6e.4 /a.FLD-abc") == []
    assert bead_links.linked(None, "FLD-abc") == []
    # the board comes from project.json; a link with no http(s) or with a login in it is no board
    assert bead_links.board(tmp_path) == {}
    for url, ok in [(BOARD, True), ("javascript:alert(1)", False), ("https://u:p@board.example.test/", False), ("", False)]:
        (tmp_path / "project.json").write_text(json.dumps({"board": {"url": url, "prefix": "FLD", "project": "fld"}}))
        assert bool(bead_links.board(tmp_path)) is ok, url


def test_a_beads_line_is_read_and_taken_out_of_the_words():
    assert bead_links.take_line("Tested first. beads: FLD-1aiv.6, FLD-9exh then more") == (["FLD-1aiv.6", "FLD-9exh"], "Tested first. then more")
    assert bead_links.take_line("No line here") == ([], "No line here")


@pytest.fixture()
def fx(tmp_path, monkeypatch):
    from r18_fixture import make
    monkeypatch.setattr(questions, "_beads", lambda ids, page_dir: {})  # no board read
    return make(tmp_path)


def test_cards_get_one_pill_per_clearly_linked_bead(fx):
    from r18_fixture import PILLS
    got = questions.build(fx)
    by = {q["n"]: q for q in got["questions"]}
    assert got["board"] == BOARD
    for n, ids in PILLS.items():
        assert by[n]["beads"] == ids, n
    assert by[39231]["context"] == "Tested on today's app first."  # the beads: line is not shown as words
    assert by[39020]["beads"] == ["FLD-9exh"]  # the decided line in Running shares the evidence section
    assert by[39305]["beads"] == [] and by[39224]["beads"] == []


def test_no_board_no_pills(fx):
    (fx / "project.json").unlink()
    got = questions.build(fx)
    assert got["board"] == "" and not any(q["beads"] for q in got["questions"])
    assert not any(r["beads"] for r in watch.build(fx)["rows"])


def test_watch_rows_get_pills_from_the_beads_line_and_their_words(fx):
    from r18_fixture import ROWS
    got = watch.build(fx)
    assert got["board"] == BOARD
    assert {r["title"]: r["beads"] for r in got["rows"]} == ROWS
    assert len(watch.GUIDE.split()) <= 60 and "beads:" in watch.GUIDE


def test_needs_you_holds_only_questions_and_running_draws_the_list():
    q, r, w = ((WEB / f).read_text() for f in ("questions.js", "running.js", "watch.js"))
    assert "watchHTML" not in q.split("function nyView")[1].split("P.nyLog")[0]
    assert "P.watchHTML(CTX)" in r
    assert ".ny " not in (WEB / "watch.css").read_text()
    assert "key: 'running', chip" in w and "ctx.go('running')" in w


def _port():
    for p in range(18700, 18740):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    pytest.skip("no free port in 18700-18739")


@pytest.fixture(scope="module")
def r18(tmp_path_factory):
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from r16_serve import start, still_running
    from r18_fixture import make
    box = tmp_path_factory.mktemp("r18")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ANNOTATE_PROTO_ROOT", str(box))
        mp.setattr(questions, "_beads", lambda ids, page_dir: {})
        pg = make(box)
        still_running(mp.setattr)
        httpd = start(pg, _port(), box)
        base = "http://127.0.0.1:%d/" % httpd.server_address[1]
        res = subprocess.run(env={**os.environ, "CHROME": str(CHROME)}, args=["node", str(HERE / "r18_browser.mjs"), base, "check"], capture_output=True, text=True, timeout=300)
        yield json.loads(res.stdout.strip().splitlines()[-1])
        httpd.shutdown()
        httpd.server_close()


def test_every_card_sits_under_its_work_even_alone(r18):
    assert "error" not in r18, r18.get("error")
    ny = r18["ny"]
    assert not ny["watch"] and ny["plain"] and None not in ny["groups"] and "null" not in ny["groups"]
    assert ny["groups"]["Server speed"] == 1 and ny["groups"]["New members for Palm Springs"] == 1  # lone ones keep their heading
    assert r18["plainList"] == ny["cards"]


def test_one_grey_bar_a_card_seen_in_light_and_dark(r18):
    for theme, b in r18["bars"].items():
        assert b["width"] == ["4px"] and len(b["colors"]) == 1, (theme, b)  # the same on every card: no colour by kind or state
        assert b["contrast"] >= 3 and b["contrast"] > b["line"], (theme, b)


def test_pills_link_to_the_board_at_bead(r18):
    from r18_fixture import PILLS
    pills = r18["ny"]["pills"]
    assert {k: [p[0] for p in v] for k, v in pills.items()} == {f"c{n}": ids for n, ids in PILLS.items()}
    assert pills["c39231"] == [["FLD-1aiv.6", BOARD + "?bead=FLD-1aiv.6", "_blank"]]
    assert "beads:" not in r18["ny"]["lead"]
    assert r18["run"]["log"] == ["FLD-9exh"]


def test_keeping_an_eye_on_is_first_in_running_with_its_pills(r18):
    run = r18["run"]
    assert run["first"] and [t for t, _ in run["rows"]] == ["Android open testing", "Store release requirements, iPhone and Android",
                                                          "Why UAT runs on merges that change nothing it checks"]
    assert run["rows"][0][1] == [BOARD + "?bead=FLD-1aiv.7", BOARD + "?bead=FLD-1aiv.9"] and run["rows"][1][1] == []


def test_the_running_tab_says_new_until_each_new_row_is_opened(r18):
    assert r18["chip"]["before"] == "New" and r18["run"]["chip"] == "New"
    assert r18["chip"]["after"] == "" and r18["chip"]["reload"] == ""


def test_phone_has_no_sideways_scroll(r18):
    for k, v in r18["phone"].items():
        assert v["scrollW"] <= v["clientW"] == 390 and v["pills"] > 0, (k, v)
