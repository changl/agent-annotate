"""Only a page whose meta asks for "ui": "next" (or the sandbox's "proto") gets the new view; every other page is untouched."""

import http.client
import json
import shutil
import threading
from pathlib import Path

import pytest

from agent_annotate.paths import WEB_DIR
from agent_annotate.sync_server import ReviewHTTPServer, make_handler


def _page(tmp_path, meta):
    page = tmp_path / "page"
    page.mkdir()
    (page / "comments.json").write_text('{"schema_version":2,"anchors":{},"archived":{}}')
    (page / "current.meta.json").write_text(json.dumps(meta))
    (page / "current.html").write_text("<html><body>Review</body></html>")
    (page / "proto").mkdir()
    (page / "proto" / "frame.js").write_text("page file")  # a page-owned file at the same path
    return page


@pytest.fixture
def serve(tmp_path):
    servers = []

    def start(meta):
        web = tmp_path / "web"
        if not web.exists():
            shutil.copytree(WEB_DIR, web)
        handler = make_handler(_page(tmp_path / str(len(servers)), meta), skill_dir=web,
                               public_base_path="/p", slug="page")
        httpd = ReviewHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)

        def get(path):
            conn = http.client.HTTPConnection(*httpd.server_address, timeout=3)
            conn.request("GET", path)
            response = conn.getresponse()
            body = response.read()
            conn.close()
            return response.status, body
        return get, web

    (tmp_path / "0").mkdir()
    (tmp_path / "1").mkdir()
    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("ui", ["next", "proto"])
def test_proto_page_gets_the_prototype(serve, ui):
    get, web = serve({"current": "v1", "history": [], "ui": ui})
    status, body = get("/p/")
    shell = (web / "proto" / "shell.html").read_bytes()
    assert status == 200 and body.split(b"<body>")[1] == shell.split(b"<body>")[1]  # the new view's shell; its files by hash (P2)
    assert b'<script src="proto/' in body and b'src="proto/frame.js"' not in body
    assert get("/p/proto/frame.js") == (200, (web / "proto" / "frame.js").read_bytes())
    assert get("/p/proto/data/nothing_yet.json") == (200, b"{}")
    assert get("/p/proto/missing.js")[0] == 404
    assert get("/p/proto/..%2Fshell.html")[0] == 404


def test_area_module_is_dispatched(serve, monkeypatch):
    import sys
    import types
    module = types.ModuleType("agent_annotate.proto_data.fakearea")
    module.build = lambda page_dir: {"page": Path(page_dir).name}
    monkeypatch.setitem(sys.modules, "agent_annotate.proto_data.fakearea", module)
    get, _ = serve({"current": "v1", "history": [], "ui": "proto"})
    assert get("/p/proto/data/fakearea.json") == (200, b'{"page": "page"}')


@pytest.mark.parametrize("meta", [[1, 2], "proto", None])
def test_non_object_meta_is_not_a_prototype(serve, meta):
    get, _ = serve(meta)
    assert get("/p/proto/frame.js")[0] == 404  # as on main: no dropped connection


def test_other_pages_render_as_today(serve):
    get, web = serve({"current": "v1", "history": []})
    status, body = get("/p/")
    assert status == 200 and b"proto/frame.js" not in body
    assert body.startswith(b"<html><body>Review") or b'id="aa-tabs"' in body
    # /proto/ paths fall through to the page's own static files, exactly as before
    assert get("/p/proto/data/questions.json")[0] == 404
    assert get("/p/proto/frame.js")[0] == 404


@pytest.mark.parametrize("meta", [{"current": "v1", "history": []}, {"current": "v1", "history": [], "ui": "classic"}])
def test_a_page_without_ui_gets_mains_shell_byte_for_byte(serve, monkeypatch, meta):
    """P1: the new view's code never runs for a page without "ui": "next". Its shell, store and meta reads are the same
    bytes with proto_data unimportable (main's code alone), and the shell is main's shell.html, not the new view's."""
    import sys
    get, web = serve(meta)
    page = Path(web).parent / "0" / "page"
    (page / "content").mkdir()  # a universal-shell page: "/" serves shell.html
    routes = ("/p/", "/p/comments.json", "/p/current.meta.json", "/p/api/history", "/p/proto/frame.js")
    seen = [get(r) for r in routes]
    monkeypatch.setitem(sys.modules, "agent_annotate.proto_data", None)  # any import of it now raises
    assert [get(r) for r in routes] == seen
    status, body = seen[0]
    shell = (web / "shell.html").read_bytes()
    assert status == 200 and body != (web / "proto" / "shell.html").read_bytes() and b"proto/" not in body
    # main's shell.html with only main's own rewrites: asset paths stamped, the page's meta tags filled
    head = shell.split(b"<script", 1)[0][:200]
    assert body.startswith(head), body[:200]
