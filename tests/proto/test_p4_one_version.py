"""P4: one version of each shared feature. The new view (ui: next) uses main's attach (attach.py, api/attach) and milestones
(milestones.py, api/board + api/milestones); the prototype's own copies are gone. Main's own tests run here again against a
flagged page; the cross-view browser check (attach in classic, see it in the new view) is in test_r16_attach.py."""

import json
from pathlib import Path

import pytest
import test_decision_api
from test_attach import *  # noqa: F401,F403  main's attach tests, collected again with the flagged server below
from test_milestones import *  # noqa: F401,F403  main's milestones tests, the same

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src/agent_annotate"


@pytest.fixture
def server(tmp_path):
    """Main's server fixture (test_decision_api.server), on a page whose meta says "ui": "next"."""
    gen = test_decision_api.server.__wrapped__(tmp_path)
    httpd, slug_dir, bus = next(gen)
    meta = slug_dir / "current.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "ui": "next"}))
    try:
        yield httpd, slug_dir, bus
    finally:
        gen.close()


def test_the_page_these_tests_serve_is_the_new_view(server):
    httpd, _, _ = server
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
    c.request("GET", "/")
    body = c.getresponse().read().decode()
    assert "proto/frame.js" in body and "proto/attach.js" in body  # web/proto/shell.html, not main's shell


def test_the_prototypes_copies_are_gone():
    assert not (SRC / "proto_data/attach.py").exists() and not (SRC / "proto_data/watch.py").exists()
    server_src = (SRC / "sync_server.py").read_text()
    assert '"/proto/attach' not in server_src and '"/proto/watch"' not in server_src
    js = {n: (SRC / "web/proto" / n).read_text() for n in ("attach.js", "watch.js")}
    assert "proto/attach" not in js["attach.js"] and "api/attach" in js["attach.js"]
    assert "proto/watch" not in js["watch.js"] and "api/milestones" in js["watch.js"] and "api/board" in js["watch.js"]


def test_the_new_view_files_under_classics_owner_keys():
    """shell.js keys a card's box 'say:<card id>' and General feedback on Review 'gf:review'; a question id is the card id."""
    js = (SRC / "web/proto/attach.js").read_text()
    assert "o === 'note' ? 'gf:review' : 'say:' + o" in js
    assert "'say:' + c.id" in (SRC / "web/shell.js").read_text() and "return 'gf:' + (DOC === 'plans'" in (SRC / "web/shell.js").read_text()


def test_marks_and_stops_reach_the_agent_in_classics_words():
    app, w = (SRC / "web/app.js").read_text(), (SRC / "web/proto/watch.js").read_text()
    for line in ("`Track as a milestone: ${m.n ? '#' + m.n + ' ' : ''}${m.title}`", "`Stop tracking: ${r.title} (${r.bead})`"):
        assert line in app and line in w


def test_no_fence_or_guide_words_were_added():
    for skill in (SRC / "skills").rglob("*.md"):
        text = skill.read_text()
        assert "```watch" not in text and "kind:" not in text, skill
