"""r16 attach (his #179; round16/attach-track cards 1-3): files on an answer or on Note from any device. 25 MB a file, 10 an
answer, card 2's types checked by content as well as name; kept beside the page in attachments/ and served by its existing
rules (pictures and PDF in the page, the rest downloads, sandboxed); kept with the draft until Send, whose round lists each
file's path with the answer. The browser tests drive system Chrome over the sandboxed fixture page; skipped without Chrome."""

import http.client
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_annotate.proto_data import attach

HERE = Path(__file__).parent
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = Path(MAC_CHROME if Path(MAC_CHROME).exists() else shutil.which("google-chrome") or MAC_CHROME)  # the Ubuntu runner has google-chrome
sys.path.insert(0, str(HERE))
from r16_attach_fixture import PDF, files, office, png  # noqa: E402


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    from r16_fixture import make
    from r16_serve import start, still_running
    box = tmp_path_factory.mktemp("r16a")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ANNOTATE_PROTO_ROOT", str(box))
        page = make(box)
        still_running(mp.setattr)
        httpd = start(page, 0, box)
        yield page, httpd.server_address[1], box
        httpd.shutdown()
        httpd.server_close()


def req(port, method, path, body=b"", length=None, ctype="application/octet-stream"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.putrequest(method, path)
    c.putheader("Content-Type", ctype)
    c.putheader("Content-Length", str(len(body) if length is None else length))
    c.endheaders()
    if body:
        c.send(body)
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    c.close()
    return out


def up(port, owner, name, body):
    from urllib.parse import quote
    s, h, b = req(port, "POST", f"/proto/attach?for={owner}&name={quote(name)}", body)
    return s, json.loads(b)


def test_size_cap_is_25_mb_and_refused_before_the_bytes_are_read(site):
    _, port, _ = site
    s, _, b = req(port, "POST", "/proto/attach?for=c39223&name=drive.mov", length=attach.MAX_BYTES + 1)  # no body sent: never read
    assert s == 413 and "the limit is 25 MB a file" in json.loads(b)["error"]
    with pytest.raises(attach.Refused, match="25 MB"):
        attach.check("big.pdf", 26 * 1024 * 1024)
    assert attach.check("ok.pdf", attach.MAX_BYTES) == "pdf"  # exactly 25 MB is taken


def test_a_type_off_the_list_is_refused_with_its_reason(site):
    _, port, _ = site
    for name in ("setup.exe", "page.html", "run.sh", "noext"):
        s, r = up(port, "c39223", name, b"MZ hello")
        assert s == 415 and "only pictures, PDF, Word, Excel, PowerPoint, CSV, text and phone video" in r["error"], (name, r)


def test_a_disguised_file_is_refused_by_its_content(site):
    page, port, _ = site
    for name, body, what in [("photo.png", b"<html><script>alert(1)</script></html>", "a PNG picture"),
                             ("flyer.pdf", b"<svg onload=alert(1)>", "a PDF"),
                             ("sheet.xlsx", office("word"), "an Excel sheet"),  # a Word file named as a sheet
                             ("notes.docx", b"PK\x03\x04 not really a zip", "a Word document"),
                             ("list.csv", b"\x00\x01\x02binary", "a CSV sheet")]:
        s, r = up(port, "c39224", name, body)
        assert s == 415 and f"isn't {what} inside" in r["error"], (name, r)
    assert not (page / "proto-attach.json").exists() or "c39224" not in json.loads((page / "proto-attach.json").read_text())


def test_ten_files_an_answer(tmp_path):
    for i in range(attach.MAX_FILES):
        attach.add(tmp_path, "q1", f"p{i}.png", png(1 + i, 1))
    with pytest.raises(attach.Refused, match="up to 10 files") as e:
        attach.add(tmp_path, "q1", "eleven.png", png(20, 1))
    assert e.value.code == 409
    attach.add(tmp_path, "q2", "other answer.png", png(20, 1))  # the cap is per answer
    assert len(attach.build(tmp_path)["files"]["q1"]) == 10


def test_pictures_and_pdf_open_in_the_page_everything_else_downloads_and_nothing_runs(site):
    _, port, _ = site
    got = {}
    for name, body in [("shot.png", png()), ("flyer.pdf", PDF), ("notes.docx", office("word")), ("sheet.xlsx", office("xl")), ("list.csv", b"a,b\n1,2\n")]:
        s, r = up(port, "c39253", name, body)
        assert s == 200, r
        got[name] = r["file"]
    for name, f in got.items():
        assert f["path"].startswith("attachments/") and f["size"] > 0
        s, h, body = req(port, "GET", "/" + f["path"])
        assert s == 200 and h["Content-Security-Policy"].startswith("sandbox") and "allow-scripts" not in h["Content-Security-Policy"]
        assert h.get("X-Content-Type-Options") == "nosniff"
        inline = name.endswith((".png", ".pdf"))
        assert ("Content-Disposition" in h) is not inline, (name, h)
        if not inline:
            assert h["Content-Disposition"].startswith("attachment;")
    assert got["shot.png"]["pic"] and not got["flyer.pdf"]["pic"] and got["notes.docx"]["badge"] == "DOC"


def test_remove_and_sent_clear_the_answer_but_keep_the_bytes(tmp_path):
    f = attach.add(tmp_path, "q1", "a.png", png())
    attach.add(tmp_path, "note", "b.pdf", PDF)
    attach.remove(tmp_path, "q1", f["id"])
    assert "q1" not in attach.build(tmp_path)["files"] and (tmp_path / f["path"]).is_file()
    attach.sent(tmp_path, ["note"])
    assert attach.build(tmp_path)["files"] == {}
    assert len(list((tmp_path / "attachments").iterdir())) == 2  # the agent still has both


def test_the_writes_are_the_prototypes_and_never_an_agents():
    src = (HERE.parent.parent / "src/agent_annotate/sync_server.py").read_text()
    assert 'if route_path in ("/proto/attach", "/proto/attach/sent") and self._is_proto():' in src
    assert 'if route_path == "/proto/attach" and self._is_proto():' in src
    assert 'startswith("agent:")' in (HERE.parent.parent / "src/agent_annotate/proto_data/attach.py").read_text()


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
            res = subprocess.run(env={**os.environ, "CHROME": str(CHROME)}, args=["node", str(HERE / "r16_attach_browser.mjs"), base, "flow", str(samples)], capture_output=True, text=True, timeout=300)
            out = json.loads(res.stdout.strip().splitlines()[-1])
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
