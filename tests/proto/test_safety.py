"""A sandbox's read-only copy of another project returns no real address and no review key; a page flagged for the new
view, like an ordinary page, returns its own data unmasked (P2)."""

import gzip
import http.client
import json
import shutil
import threading

import pytest

from agent_annotate.paths import WEB_DIR
from agent_annotate.proto_data import scrub, scrub_json
from agent_annotate.sync_server import ReviewHTTPServer, make_handler

REAL = "pat.doe@realmail.test"
COMPANY = "support@fastlanedrive.com"
KEY = "FAKEreviewKEY0123456789abcdef"
TEXT = f"Ask {COMPANY} or\n{REAL}; see https://h.ts.net/annotate/reviews/x/#review={KEY} and icon@2x.png"


def test_scrub_masks_every_address_and_key():
    out = scrub(TEXT)
    assert REAL not in out and COMPANY not in out and KEY not in out
    assert out.count("member@example.com") == 2 and "#review=redacted" in out and "icon@2x.png" in out
    assert scrub("member@example.com") == "member@example.com"
    assert scrub(COMPANY) == "member@example.com"  # no company exemption


ENC = "pat.doe%40realmail.test"
ENC_TEXT = (f"[mail](mailto:{ENC}) and [open](https://h.ts.net/annotate/reviews/x/#%72eview={KEY}) "
            f"and h.ts.net/x/#a=1&r%65view={KEY}&b=2 and pat.doe&#64;realmail.test")


def test_scrub_masks_encoded_addresses_and_keys():
    out = scrub(ENC_TEXT)
    assert "realmail" not in out and KEY not in out
    assert "[mail](mailto:member@example.com)" in out and "(https://h.ts.net/annotate/reviews/x/#review=redacted)" in out
    assert scrub("https://h/x?q=a%20b&c=1") == "https://h/x?q=a%20b&c=1"  # nothing hidden: left byte for byte
    raw = json.dumps({"text": ENC_TEXT})
    assert "realmail" not in scrub_json(raw) and KEY not in scrub_json(raw)


@pytest.mark.parametrize("fn", [lambda t: scrub(t, escaped=True), scrub_json])
def test_escaped_json_stays_valid(fn):
    """An address right after an escape (\\n, \\u00e9) must not eat the escape."""
    raw = json.dumps({REAL: f"line\n{REAL}\té{COMPANY} \\{REAL}"})  # ensure_ascii writes é
    out = json.loads(fn(raw))
    assert REAL not in json.dumps(out) and COMPANY not in json.dumps(out)
    assert out == {"member@example.com": "line\nmember@example.com\témember@example.com \\member@example.com"}


@pytest.fixture
def serve(tmp_path):
    servers = []

    def start(meta):
        web = tmp_path / "web"
        if not web.exists():
            shutil.copytree(WEB_DIR, web)
        page = tmp_path / str(len(servers)) / "page"
        page.mkdir(parents=True)
        card = {"id": "c1", "anchor_id": "a1", "author": REAL, "author_email": REAL, "author_name": "Pat", "text": TEXT + ENC_TEXT,
                "version": "v1"}
        (page / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"a1": [card]}, "archived": {}}))
        (page / "current.meta.json").write_text(json.dumps(meta))
        (page / "current.html").write_text("<html><body>Review</body></html>")
        handler = make_handler(page, skill_dir=web, public_base_path="/p", slug="page", local_author=REAL)
        httpd = ReviewHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)

        def get(path, gz=False):
            conn = http.client.HTTPConnection(*httpd.server_address, timeout=5)
            conn.request("GET", path, headers={"Accept-Encoding": "gzip"} if gz else {})
            r = conn.getresponse()
            body = r.read()
            if r.getheader("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            conn.close()
            return r.status, body.decode()
        return get

    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


@pytest.mark.parametrize("path", ["/p/comments.json", "/p/api/comments", "/p/api/identity", "/p/api/history"])
@pytest.mark.parametrize("gz", [False, True])
def test_a_copys_replies_are_masked(serve, path, gz):
    status, body = serve({"current": "v1", "history": [], "ui": "proto", "proto_copy_of": "rebex"})(path, gz)
    assert status == 200
    assert REAL not in body and COMPANY not in body and KEY not in body and "realmail" not in body
    json.loads(body)


def test_ordinary_page_is_unchanged(serve):
    get = serve({"current": "v1", "history": []})
    assert REAL in get("/p/comments.json")[1]
    assert REAL in get("/p/api/identity")[1]


@pytest.mark.parametrize("ui", ["next", "proto"])
@pytest.mark.parametrize("path", ["/p/comments.json", "/p/api/comments", "/p/api/identity", "/p/proto/data/history.json",
                                  "/p/proto/data/questions.json", "/p/proto/data/links.json"])
def test_json_on_a_flagged_page_is_unmasked(serve, ui, path, monkeypatch):
    """P2: masking is for a sandbox's copies only; a flagged page shows its own people and words as classic does."""
    from agent_annotate import proto_data
    monkeypatch.setattr(proto_data, "POOLED", set())  # built here, in this test's sandbox, not in a worker reading this Mac
    status, body = serve({"current": "v1", "history": [{"version": "v1", "label": f"for {REAL}"}], "ui": ui})(path, True)
    assert status == 200, body
    json.loads(body)
    seen = {k: body.count(k) for k in (REAL, "member@example.com", "review=redacted")}  # counted: a big body's diff takes minutes
    # links.json names no person since P8b (no People page); it must still mask nothing
    assert (seen[REAL] or path.endswith("links.json")) and not seen["member@example.com"] and not seen["review=redacted"], seen
