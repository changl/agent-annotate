"""P8a: the first gaps with classic, closed in the new view (ui: next) on a flagged sandbox page.

1. Plans (D2, D5): Reference lists classic's plans as Proposed, Approved and For reference, with kind and filter chips, and
   opens the newest revision marked against the one before, with the list of revisions beside it.
2. An archived or consolidated page opens read-only, as classic shows it (tests/browser/test_archive_browser.py).
3. The long-page archive notice: this page's size and each archive page's, as classic's Documents (test_long_pages_browser.py).

Browser runs (p8a_browser.mjs) launch Chrome: M1 Max 16 and CI only, never the M5 Max.
"""
import http.client
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from test_r18 import CHROME, _port

from agent_annotate import proto_data
from agent_annotate.sync_server import ReviewHTTPServer, make_handler

HERE = Path(__file__).parent


def _get(httpd, path, body=None):
    conn = http.client.HTTPConnection(*httpd.server_address, timeout=30)
    conn.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None,
                 {"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"} if body is not None else {})
    r = conn.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    conn.close()
    return out


@pytest.fixture
def served(tmp_path, monkeypatch):
    import threading

    from r16_serve import still_running
    monkeypatch.setattr(proto_data, "POOLED", set())  # built here, not in a worker process
    monkeypatch.setenv("ANNOTATE_PROTO_ROOT", str(tmp_path))
    still_running(monkeypatch.setattr)
    servers = []

    def start(page):
        httpd = ReviewHTTPServer(("127.0.0.1", 0), make_handler(page, slug=page.name, bus_dir=tmp_path / "bus",
                                                                 local_author="member@example.com"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return httpd
    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


def test_an_archived_page_says_read_only_in_its_first_read_and_takes_no_writes(tmp_path, served):
    from p8a_fixture import make
    page = make(tmp_path, archived=True)
    httpd = served(page)
    assert json.loads(_get(httpd, "/proto/data/head.json")[2])["read_only"] is True
    assert _get(httpd, "/")[0] == 200 and b"proto/" in _get(httpd, "/")[2]  # an archived page is not redirected: the new view, read-only
    code, _, body = _get(httpd, "/api/comments", {"anchor_id": "s:sign-in", "text": "hi", "version": "v1"})
    assert code == 410 and b"read-only" in body
    (page / "archived.json").rename(page / "was-archived.json")
    assert "read_only" not in json.loads(_get(httpd, "/proto/data/head.json")[2])


def test_a_consolidated_page_opens_read_only_with_archived_1(tmp_path, served):
    """classic: the address goes to the new page; ?archived=1 shows the old one read-only (sync_server._redirect_moved)."""
    from p8a_fixture import make
    page = make(tmp_path)
    (page / "consolidated.json").write_text(json.dumps({"target": {"project": "p", "slug": "merged"}}))
    httpd = served(page)
    assert _get(httpd, "/")[0] == 503  # its new page is not published in this sandbox: classic says so too
    code, _, body = _get(httpd, "/?archived=1")
    assert code == 200 and b"proto/" in body
    assert json.loads(_get(httpd, "/proto/data/head.json")[2])["read_only"] is True


def test_the_new_view_draws_read_only_from_head_json():
    frame, q = [(HERE.parents[1] / "src/agent_annotate/web/proto" / n).read_text() for n in ("frame.js", "questions.js")]
    assert "P.readOnly = !!(meta && meta.read_only)" in frame and "if (P.readOnly) return archChip();" in frame
    assert "const openSend = key => sendable() && !P.readOnly && " in frame and "sendP.note && !P.readOnly ?" in frame
    assert "const isWaiting = q => !P.readOnly && " in q and "D.questions.filter(q => P.readOnly || asks(q))" in q


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from p8a_fixture import make
    from r16_serve import start, still_running
    box = tmp_path_factory.mktemp("p8a")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ANNOTATE_PROTO_ROOT", str(box))
        page, arch = make(box), make(box, archived=True, slug="fld-archived")
        still_running(mp.setattr)
        a, b = start(page, _port(), box), start(arch, _port(), box)
        bases = ["http://127.0.0.1:%d/" % h.server_address[1] for h in (a, b)]
        res = subprocess.run(["node", str(HERE / "p8a_browser.mjs"), *bases, "check"], capture_output=True, text=True, timeout=300,
                             env={**os.environ, "CHROME": str(CHROME)})
        for h in (a, b):
            h.shutdown()
            h.server_close()
    got = json.loads(res.stdout.strip().splitlines()[-1])
    assert "error" not in got, got.get("error")
    return got


def test_every_gap_fits_a_phone(browser):
    for k, v in browser.items():
        assert v["scrollW"] <= v["clientW"], (k, v["scrollW"], v["clientW"])
        if k.endswith("-390-light"):
            assert v["clientW"] == 390, k


def test_plans_in_reference_as_classic_lists_them(browser):
    for w in ("1440", "390"):
        p = browser[f"plans-{w}-light"]
        rows = dict(p["rows"])
        # classic's index: hidden and archive pages out; the approved ones Approved; a plan with a card waiting on him Proposed
        assert {"tester-tracking", "route-central", "dns-records", "decision-route-row"} <= set(rows) and not {"rally-email", "rally-archive", "archive-2026-10-20"} & set(rows)
        assert rows["route-central"] == rows["decision-route-row"] == "Approved" and rows["dns-records"] == "Proposed" and rows["tester-tracking"] == "For reference"
        assert [c.split(" ")[0] for c in p["chips"]] == ["All", "Proposed", "Approved", "For"]
        assert p["chips"][1].endswith(" 1") and p["chips"][2].endswith(" 2")
        # D5: the newest revision, marked against the one before, with the list of revisions beside it
        assert len(p["revs"]) == 2 and "newest" in p["revs"][0] and p["revbar"].startswith("Revision 2 of 2")
        assert "new" in " ".join(p["ins"]) and "old" in " ".join(p["del"])


def test_an_archived_page_opens_read_only_as_classic_shows_it(browser):
    for w in ("1440", "390"):
        a = browser[f"archived-{w}-light"]
        assert a["ro"] and not a["send"] and not a["fab"] and not a["note"] and not a["need"], a
        assert a["waiting"] in ("0 waiting", ""), a["waiting"]  # nothing waits on him
        assert a["cards"] == a["prompts"] == a["roMarks"] > 0 and a["textareas"] == 0 and a["choices"] == 0
        assert a["head"].startswith("This page is archived")
        live = browser[f"live-{w}-light"]
        assert not live["ro"] and live["textareas"] > 0 and live["roMarks"] == 0
    assert browser["archived-1440-light"]["chip"] == "Archived · read-only"


def test_the_long_page_archive_notice_shows_as_in_classic(browser):
    for w in ("1440", "390"):
        x = browser[f"archive-{w}-light"]
        assert [a for a, _ in x["archives"]] == ["archive-2026-10-20"]
        assert x["archives"][0][1].startswith("Finished · 3 sections · 4 screenshots")
        assert "Now · 2 sections · 1 screenshot" in x["me"]
