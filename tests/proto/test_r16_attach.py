"""r16 attach (his #179; round16/attach-track cards 1-3) in the new view, on main's api/attach since P4: files on an answer or
on Note from any device, kept with the draft until Send, whose round lists each file's path with the answer. The limits, the
content checks and how the files are served are main's (tests/test_attach.py, run on a flagged page in test_p4_one_version.py).
The browser tests drive system Chrome over the sandboxed fixture page; skipped without Chrome."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = Path(MAC_CHROME if Path(MAC_CHROME).exists() else shutil.which("google-chrome") or MAC_CHROME)  # the Ubuntu runner has google-chrome
sys.path.insert(0, str(HERE))
from r16_attach_fixture import files  # noqa: E402


def _browser(mode, base, samples):
    res = subprocess.run(["node", str(HERE / "r16_attach_browser.mjs"), base, mode, str(samples)], env={**os.environ, "CHROME": str(CHROME)},
                         capture_output=True, text=True, timeout=300)
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_a_file_attached_in_classic_shows_in_the_new_view(tmp_path, monkeypatch):
    """One page, two views: classic's picker puts a file on card #39223; the page is flipped to ui: next; the new view
    shows it on the same card, from the server, and can take it off there."""
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from r16_fixture import make
    from r16_serve import start, still_running
    monkeypatch.setenv("ANNOTATE_PROTO_ROOT", str(tmp_path))
    samples = files(tmp_path / "samples")
    page = make(tmp_path)
    still_running(monkeypatch.setattr)
    meta = page / "current.meta.json"
    flagged = json.loads(meta.read_text())
    meta.write_text(json.dumps({k: v for k, v in flagged.items() if k != "ui"}))  # classic
    (page / "content").mkdir()  # classic's shell serves a page with chrome-free documents
    shutil.copyfile(page / "versions/v1.html", page / "content/v1.html")
    httpd = start(page, 0, tmp_path)
    from agent_annotate.sync_server import WEB_DIR
    httpd.RequestHandlerClass.skill_dir = WEB_DIR  # as `annotate serve` passes it
    base = "http://127.0.0.1:%d/" % httpd.server_address[1]
    try:
        classic = _browser("classic", base, samples)
        assert "error" not in classic, classic["error"]
        meta.write_text(json.dumps(flagged))  # the new view
        nxt = _browser("next", base, samples)
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert "error" not in nxt, nxt["error"]
    assert classic["chips"] == ["eventcreate-page.png"] and classic["shell"] == "classic"
    assert nxt["chips"] == ["eventcreate-page.png"] and nxt["shell"] == "next"
    assert nxt["afterRemove"] == {}  # × in the new view took it off the answer classic put it on


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from r16_fixture import make
    from r16_serve import start, still_running
    box = tmp_path_factory.mktemp("r16af")
    samples = files(box / "samples")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ANNOTATE_PROTO_ROOT", str(box))
        page = make(box)
        still_running(mp.setattr)
        httpd = start(page, 0, box)
        base = "http://127.0.0.1:%d/" % httpd.server_address[1]
        try:
            out = _browser("flow", base, samples)
        finally:
            httpd.shutdown()
            httpd.server_close()
    assert "error" not in out, out["error"]
    rounds = [json.loads(x) for x in (page / "rounds.ndjson").read_text().splitlines() if x.strip()]
    return out, rounds, page


def test_attach_sits_at_the_right_end_of_every_words_box_and_the_phone_picker_offers_the_camera(flow):
    a = flow[0]["attach"]
    assert a["buttons"] == a["cards"] == 10 and a["rightEnd"], a
    assert a["multiple"] and not a["capture"] and "image/*" in a["accept"] and ".docx" in a["accept"] and ".xlsx" in a["accept"]


def test_each_file_shows_before_send_and_the_saved_line_counts_them(flow):
    out = flow[0]
    by = {c["name"]: c for c in out["chips"]}  # in the order each finished uploading
    assert set(by) == {"eventcreate-page.png", "FastLanesGiving Miami flyer.pdf", "Chapter events December.xlsx"}
    assert by["eventcreate-page.png"]["thumb"] and by["FastLanesGiving Miami flyer.pdf"]["badge"] == "PDF" and by["Chapter events December.xlsx"]["badge"] == "XLS"
    assert all(c["size"].endswith(("KB", "MB")) and not c["up"] for c in out["chips"])
    assert out["saved"].startswith("Saved · your words + 3 files · goes with Send"), out["saved"]


def test_refused_files_say_why_in_the_browser(flow):
    out = flow[0]
    assert "“tool.exe” isn't a file the agent can take" in out["refused"]
    assert "“photo.png” isn't a PNG picture inside" in out["disguised"]["why"] and out["disguised"]["chips"] == 0


def test_note_takes_a_pasted_picture(flow):
    out = flow[0]
    assert len(out["note"]) == 1 and out["note"][0]["name"].startswith("Pasted picture") and out["note"][0]["thumb"]
    assert "written" in out["noteMark"]  # files alone make Note something to send


def test_the_draft_with_its_files_survives_a_reload_and_reaches_another_device(flow):
    out = flow[0]
    assert len(out["reload"]) == 3
    assert out["device2"] == {"files": out["reload"], "words": "The flyer HQ sent has the page link."}
    assert out["afterRemove"] == out["reload"][1:]  # × on the other device took the first off


def test_the_round_lists_each_files_path_with_the_answer(flow):
    out, rounds, page = flow
    assert "+ 2 files" in out["sheet"] and out["receipt"].startswith("Sent")
    ans = {a["comment_id"]: a for r in rounds for a in r.get("answers", [])}
    text = ans["c39223"]["text"]
    assert text.startswith("The flyer HQ sent has the page link.\n\n2 files attached:")
    paths = [ln.rsplit(": ", 1)[1] for ln in text.splitlines() if ln.startswith("- ")]
    assert len(paths) == 2 and all(Path(p).is_file() and Path(p).parent == (page / "attachments").resolve() for p in paths), paths
    assert any("Pasted picture" in json.dumps(r) and "/attachments/" in json.dumps(r) for r in rounds)  # Note's file went too
    assert out["after"] == {}  # sent: the answers start empty, the bytes stay for the agent
