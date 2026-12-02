"""Round 18: files on an answer or on General feedback, kept on the server until Send (attach.py)."""

import http.client
import io
import json
import time
import zipfile

from test_decision_api import _call, _card, server  # noqa: F401

from agent_annotate import attach, cli

REVIEWER = "chang@example.com"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n%fake\n"


def _docx() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", "<w/>")
    return out.getvalue()


def _raw(httpd, method, path, body=b"", author=REVIEWER, length=None):
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
    headers = {"X-Annotate-Agent": author} if author.startswith("agent:") else {
        "Host": "review.example.test", "Cf-Access-Authenticated-User-Email": author,
        "Cf-Access-Jwt-Assertion": "inert-proxy-validated-assertion"}
    headers["Content-Length"] = str(len(body) if length is None else length)
    conn.putrequest(method, path, skip_host=not author.startswith("agent:"), skip_accept_encoding=True)
    for k, v in headers.items():
        conn.putheader(k, v)
    conn.endheaders()
    if body:
        conn.send(body)
    resp = conn.getresponse()
    raw, head = resp.read(), dict(resp.getheaders())
    conn.close()
    try:
        return resp.status, json.loads(raw), head
    except ValueError:
        return resp.status, raw, head


def _up(httpd, owner, name, body, **kw):
    return _raw(httpd, "POST", f"/api/attach?for={owner}&name={name}", body, **kw)


def test_a_file_uploads_at_once_and_another_device_sees_it_on_the_unsent_answer(server):  # noqa: F811
    httpd, slug_dir, _ = server
    status, body, _ = _up(httpd, "say:abc123", "shot.png", PNG)
    assert status == 200
    f = body["file"]
    assert f["path"].startswith("attachments/") and f["path"].endswith("-shot.png") and f["pic"] and f["size"] == len(PNG)
    assert (slug_dir / f["path"]).read_bytes() == PNG
    # Another device reads the same answer's files; attach.json itself is never served.
    status, got, _ = _raw(httpd, "GET", "/api/attach", author="someone-else@example.com")
    assert status == 200 and got["files"]["say:abc123"][0]["id"] == f["id"]
    assert got["dir"] == str(slug_dir.resolve()) and got["url"] is None
    assert _raw(httpd, "GET", "/attach.json")[0] == 404
    # The same file twice is one.
    _up(httpd, "say:abc123", "shot.png", PNG)
    assert len(attach.files(slug_dir)["say:abc123"]) == 1


def test_limits_and_refusals_say_why(server):  # noqa: F811
    httpd, slug_dir, _ = server
    status, body, _ = _up(httpd, "gf:review", "tool.exe", b"MZ")
    assert status == 415 and "only pictures, PDF, Word, Excel, PowerPoint, CSV, text and phone video" in body["error"]
    status, body, _ = _up(httpd, "gf:review", "fake.png", b"<html>not a picture</html>")
    assert status == 415 and "isn't a PNG picture inside" in body["error"]
    # Refused by its size before the body is read.
    status, body, _ = _raw(httpd, "POST", "/api/attach?for=gf:review&name=big.pdf", b"", length=25 * 1024 * 1024 + 1)
    assert status == 413 and "the limit is 25 MB a file" in body["error"]
    assert _up(httpd, "gf:review", "empty.txt", b"", length=0)[0] in (400, 411)
    for i in range(10):
        assert _up(httpd, "gf:review", f"n{i}.txt", f"note {i}".encode())[0] == 200
    status, body, _ = _up(httpd, "gf:review", "n10.txt", b"one more")
    assert status == 409 and "up to 10 files" in body["error"]
    assert _up(httpd, "gf:review", "deck.docx", _docx())[0] == 409  # still the eleventh
    assert _up(httpd, "say:x", "deck.docx", _docx())[0] == 200  # checked inside: a real Word file
    assert _up(httpd, "say:x", "deck.docx.xlsx", _docx())[0] == 415  # a Word file named as Excel


def test_agents_cannot_attach_or_read_drafts(server):  # noqa: F811
    httpd, _, _ = server
    assert _up(httpd, "say:abc", "shot.png", PNG, author="agent:test")[0] == 403
    assert _raw(httpd, "GET", "/api/attach", author="agent:test")[0] == 403


def test_pictures_and_pdf_open_in_the_page_everything_else_downloads_nothing_runs(server):  # noqa: F811
    httpd, _, _ = server
    png = _up(httpd, "say:a", "shot.png", PNG)[1]["file"]["path"]
    pdf = _up(httpd, "say:a", "spec.pdf", PDF)[1]["file"]["path"]
    doc = _up(httpd, "say:a", "brief.docx", _docx())[1]["file"]["path"]
    txt = _up(httpd, "say:a", "page.md", b"<script>alert(1)</script>")[1]["file"]["path"]
    for path, inline in ((png, True), (pdf, True), (doc, False), (txt, False)):
        status, _, head = _raw(httpd, "GET", "/" + path)
        assert status == 200 and head["Content-Security-Policy"] == "sandbox", path
        assert ("Content-Disposition" not in head) == inline, path


def test_removing_a_file_frees_its_bytes_unless_another_answer_holds_them(server):  # noqa: F811
    httpd, slug_dir, _ = server
    f = _up(httpd, "say:a", "shot.png", PNG)[1]["file"]
    _up(httpd, "say:b", "shot.png", PNG)
    assert _raw(httpd, "DELETE", f"/api/attach?for=say:a&id={f['id']}")[0] == 200
    assert (slug_dir / f["path"]).exists()  # say:b still holds it
    _raw(httpd, "DELETE", f"/api/attach?for=say:b&id={f['id']}")
    assert not (slug_dir / f["path"]).exists() and attach.files(slug_dir) == {}


def test_sent_files_stay_while_an_answer_quotes_them_and_go_when_it_is_removed(server):  # noqa: F811
    httpd, slug_dir, _ = server
    card = _call(httpd, "POST", "/api/comments", _card())[1]
    f = _up(httpd, "say:" + card["id"], "shot.png", PNG)[1]["file"]
    proof = slug_dir / "attachments" / "approval-0123.png"  # an agent's file: never tracked, never swept
    proof.write_bytes(PNG)
    words = f"See the picture.\n\n1 file:\n- shot.png (1 KB): {slug_dir.resolve()}/{f['path']}"
    assert _call(httpd, "POST", f"/api/comments/{card['id']}/decision", {"verdict": "accept"}, author=REVIEWER)[0] == 200
    assert _call(httpd, "POST", f"/api/comments/{card['id']}/reply", {"text": words}, author=REVIEWER)[0] in (200, 201)
    status, body, _ = _raw(httpd, "POST", "/api/attach/sent",
                           json.dumps({"for": "say:" + card["id"], "ids": [f["id"]]}).encode())
    assert status == 200 and body["gone"] == []
    assert attach.files(slug_dir) == {} and (slug_dir / f["path"]).exists()  # the answer starts empty; the agent has the file
    # Deleting the unsent note removes the words that quoted it: the next sweep frees the bytes.
    replies = lambda: _call(httpd, "GET", "/comments.json", author=REVIEWER)[1]["anchors"]["s:a"][0]["replies"]  # noqa: E731
    assert _raw(httpd, "POST", "/api/attach/sweep", b"{}")[1]["gone"] == []  # still quoted
    for _ in range(30):  # a reply's late write can put it back once; delete until it holds
        if not replies():
            break
        _call(httpd, "DELETE", f"/api/comments/{card['id']}/replies/0?ts={replies()[0]['ts']}", author=REVIEWER)
        time.sleep(0.1)
    status, body, _ = _raw(httpd, "POST", "/api/attach/sweep", b"{}")
    assert status == 200 and body["gone"] == [f["path"]]
    assert not (slug_dir / f["path"]).exists() and proof.exists()


def test_sent_bytes_never_outlive_thirty_days(tmp_path):
    f = attach.add(tmp_path, "say:a", "shot.png", PNG)
    attach.sent(tmp_path, "say:a", [f["id"]])
    sent_at = json.loads((tmp_path / attach.FILE).read_text())["sent"][f["path"]]
    assert attach.sweep(tmp_path, lambda rel: True, now_ms=sent_at + attach.KEEP_SENT_MS) == []
    assert attach.sweep(tmp_path, lambda rel: True, now_ms=sent_at + attach.KEEP_SENT_MS + 1) == [f["path"]]
    assert not (tmp_path / f["path"]).exists()


def test_the_tailnet_address_is_given_for_another_mac(server, tmp_path, monkeypatch):  # noqa: F811
    httpd, _, _ = server
    state = tmp_path / "state"
    state.mkdir()
    import agent_annotate.sync_server as sync
    monkeypatch.setattr(sync, "STATE_DIR", state)
    project = "bus"  # the fixture's bus folder names the project
    (state / f"{project}.json").write_text(json.dumps({"slugs": {"review": {
        "public_url": "https://mac.tail0000.ts.net/annotate/p/review/"}}}))
    assert _raw(httpd, "GET", "/api/attach")[1]["url"] == "https://mac.tail0000.ts.net/annotate/p/review/"
    (state / f"{project}.json").write_text(json.dumps({"slugs": {"review": {"public_url": "https://cf.example.com/review/"}}}))
    assert _raw(httpd, "GET", "/api/attach")[1]["url"] is None  # behind Cloudflare Access: no URL an agent can curl


def test_the_inbox_prints_an_answers_file_lines_whole(tmp_path):
    words = ("Use this one.\n\n2 files:\n- shot.png (1 KB): /pages/demo/attachments/0123456789ab-shot.png"
             " · https://mac.tail0000.ts.net/p/demo/attachments/0123456789ab-shot.png\n"
             "- spec.pdf (1 KB): /pages/demo/attachments/ba9876543210-spec.pdf")
    store = {"anchors": {"s:a": [{"id": "aaaaaaaaaaaa", "anchor_id": "s:a", "text": "Which?", "status": "open",
                                  "decision_request": {"prompt": "Which?"},
                                  "decision": {"verdict": "comment", "text": words, "by": "r@x"}}]}}
    event = {"ts": "2026-12-01T10:00:00Z", "event": "round_submitted", "comment_id": "aaaaaaaaaaaa",
             "author": "r@x", "decision": "comment"}
    lines = cli._compact_inbox([event], store, cli._comment_texts(store), [], "demo")
    assert words in "\n".join(lines)
