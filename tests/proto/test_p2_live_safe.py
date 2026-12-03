"""P2: the new view (meta "ui": "next") is safe on a real page.

- History and its counts read the whole store, cold generations included, as /api/history does.
- The new shell's files are named by content hash and cached for good, as classic's /assets/<stamp>/.
- The sign-in gate and the #review= session exchange reach the new shell; its code loads before sign-in, its data does not.
- The evidence seal (approval_catalog.seal_review) stays on, and an answer from the new view carries its card's seal.
Masking on copies only: test_safety.py. Sign-in in a real browser: test_p2_signin_browser.py.
"""

import http.client
import json
import re
import shutil
import threading
from pathlib import Path

import pytest
from test_cold_store import _page, _split_with
from test_signin import _configure, world  # noqa: F401

from agent_annotate import cold, proto_data, signin, store
from agent_annotate.paths import WEB_DIR
from agent_annotate.sync_server import ReviewHTTPServer, make_handler

HERE = Path(__file__).parent


def _flag(page: Path, **more) -> None:
    meta = page / "current.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "ui": "next", **more}))


@pytest.fixture
def serve(monkeypatch):
    monkeypatch.setattr(proto_data, "POOLED", set())  # built here, in the test's sandbox, not in a worker process
    servers = []

    def start(page: Path, web: Path = WEB_DIR):
        httpd = ReviewHTTPServer(("127.0.0.1", 0), make_handler(page, slug="page", bus_dir=page / "bus", skill_dir=web,
                                                                 local_author="reviewer@example.test"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)

        def get(path, method="GET", body=None):
            conn = http.client.HTTPConnection(*httpd.server_address, timeout=30)
            conn.request(method, path, json.dumps(body) if body is not None else None,
                         {"Content-Type": "application/json"} if body is not None else {})
            r = conn.getresponse()
            out = r.status, dict(r.getheaders()), r.read()
            conn.close()
            return out
        return get
    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


def _items(data):
    return [c for part in ("anchors", "archived") for v in (data.get(part) or {}).values() for c in v]


def test_history_on_a_split_page_counts_what_api_history_reads(tmp_path, monkeypatch, serve):
    monkeypatch.setattr(cold, "MIN_ITEMS", 5)
    page = _page(tmp_path / "p")
    rounds = [{"id": f"r{i}", "ts": f"2026-01-0{i}T00:00:00Z", "version": v, "answers": [{"comment_id": "settled", "text": "Yes"}]}
              for i, v in ((1, "v1"), (2, "v2"))]
    (page / "rounds.ndjson").write_text("".join(json.dumps(r) + "\n" for r in rounds))
    _split_with(page, None, monkeypatch)
    hot = json.loads((page / "comments.json").read_text())
    assert cold.KEY in hot and list((page / ".cold").glob("*.json"))  # really split: settled feedback is cold
    whole = _items(store.read_comments(page))
    assert len(_items(hot)) < len(whole)
    _flag(page)
    get = serve(page)
    status, _, body = get("/proto/data/history.json")
    assert status == 200, body
    mine = json.loads(body)
    status, _, body = get("/api/history")
    assert status == 200, body
    api = json.loads(body)
    assert mine["sends"] == len(api["rounds"]) == 2
    assert set(mine["versions"]) == {v["version"] for v in api["versions"]}
    per = {}
    for c in whole:
        per[c.get("version") or ""] = per.get(c.get("version") or "", 0) + 1
    assert {v: d["items"] for v, d in mine["versions"].items()} == {v: per.get(v, 0) for v in mine["versions"]}
    assert sum(d["items"] for d in mine["versions"].values()) == sum(per.get(v["version"], 0) for v in api["versions"])


def _shell_refs(body: bytes) -> dict:
    return {m[2]: m[1] for m in re.finditer(r'"proto/(\d+)/([\w.-]+)"', body.decode())}


def test_the_new_views_files_are_named_by_hash_and_change_when_a_file_changes(tmp_path, serve):
    web = tmp_path / "web"
    shutil.copytree(WEB_DIR, web)
    page = _page(tmp_path / "p")
    _flag(page)
    get = serve(page, web)
    status, headers, shell = get("/")
    assert status == 200 and headers["Cache-Control"].startswith("no-store")
    refs = _shell_refs(shell)
    assert set(refs) == {"tokens.css", "frame.css", "icons.js", "attach.js", "frame.js"}  # the shell's own five, by hash
    assets = json.loads(re.search(rb"window\.ProtoAssets=(\{.*?\})</script>", shell)[1])
    assert set(assets) == {f.name for f in (web / "proto").iterdir() if f.suffix in (".js", ".css")}  # what frame.js loads by name
    status, headers, body = get(f"/proto/{refs['frame.js']}/frame.js")
    assert status == 200 and body == (web / "proto" / "frame.js").read_bytes()
    assert headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert get(f"/proto/1{refs['frame.js']}/frame.js")[0] == 404  # an invented hash is never served
    assert get("/proto/frame.js")[0] == 200  # the unhashed name still answers

    (web / "proto" / "frame.js").write_text((web / "proto" / "frame.js").read_text() + "\n// changed\n")
    after = _shell_refs(get("/")[2])
    assert after["frame.js"] != refs["frame.js"] and after["tokens.css"] == refs["tokens.css"]
    assert get(f"/proto/{refs['frame.js']}/frame.js")[0] == 404  # the old URL: never these new bytes under it
    assert get(f"/proto/{after['frame.js']}/frame.js")[0] == 200

    # a stylesheet's @import names its sibling by hash, so a change to the sibling changes the stylesheet's URL too
    q = assets["questions.css"]
    css = get(f"/proto/{q}/questions.css")[2].decode()
    ny = re.search(r"url\(\.\./(\d+)/needs-you\.css\)", css)
    assert ny and ny[1] == assets["needs-you.css"] and get(f"/proto/{ny[1]}/needs-you.css")[0] == 200
    (web / "proto" / "needs-you.css").write_text((web / "proto" / "needs-you.css").read_text() + "\n/* changed */\n")
    again = json.loads(re.search(rb"window\.ProtoAssets=(\{.*?\})</script>", get("/")[2])[1])
    assert again["needs-you.css"] != assets["needs-you.css"] and again["questions.css"] != q


def test_frame_loads_each_tab_by_its_hash():
    frame = (HERE.parents[1] / "src/agent_annotate/web/proto/frame.js").read_text()
    assert "href: asset(`${a}.css`)" in frame and "src: asset(`${a}.js`)" in frame and "`proto/${a}.js`" not in frame


def test_sealing_stays_on_and_an_answer_carries_its_cards_seal(tmp_path, serve):
    page = _page(tmp_path / "p")
    _flag(page)
    get = serve(page)
    status, _, html = get("/content?v=v3")
    assert status == 200
    meta = json.loads(re.search(rb"window\.__ANNOTATE_CONTENT_META__=(.*?);</script>", html)[1])
    token = meta["evidence"].get("now")  # the open question on v3: sealed as the new view shows it
    assert token and token["view"] and token["revision"]
    status, _, body = get("/api/comments/now/decision", "POST", {"verdict": "select", "option_id": "a", "text": "A", "evidence": token})
    assert status == 200, body
    decision = next(c for c in _items(store.read_comments(page)) if c["id"] == "now")["decision"]
    assert decision["evidence"]["view"] == token["view"] and decision["evidence"]["view_revision"] == token["revision"]
    q = (HERE.parents[1] / "src/agent_annotate/web/proto/questions.js").read_text()
    assert "window\\.__ANNOTATE_CONTENT_META__=" in q and "option_id: d.pick, evidence, defer_push: true" in q


# ── the sign-in gate and the review link, over HTTP (Chrome: test_p2_signin_browser.py) ──

def _next(world):  # noqa: F811
    _flag(world["pages"]["proj"]["dir"])


def test_a_signed_out_funnel_visitor_gets_the_new_shell_and_its_code_but_no_data(world, monkeypatch):  # noqa: F811
    _configure(monkeypatch)
    _next(world)
    request = world["request"]
    code, _, shell = request("proj", "")
    assert code == 200 and f'<meta name="annotate-signin" content="{signin.ROUTE}/login?next=">' in shell
    assert 'id="p-tabs"' in shell and "Private proj content" not in shell
    refs = _shell_refs(shell.encode())
    for name, stamp in refs.items():  # the shell's code loads before sign-in, as classic's shell.js does
        assert request("proj", f"proto/{stamp}/{name}")[0] == 200, name
    for path in ("proto/data/head.json", "proto/data/questions.json", "current.meta.json", "proto/frame.js"):
        assert request("proj", path)[0] == 403, path  # data, and the unhashed names, wait for a session
    frame = (HERE.parents[1] / "src/agent_annotate/web/proto/frame.js").read_text()
    assert "if (!(await session())) return;" in frame and "signin.content + encodeURIComponent(" in frame


def test_a_classic_page_does_not_open_the_new_views_files_to_strangers(world, monkeypatch):  # noqa: F811
    _configure(monkeypatch)
    request = world["request"]
    stamp = proto_data._stamp(WEB_DIR / "proto" / "frame.js")
    assert request("proj", f"proto/{stamp}/frame.js")[0] == 403


def test_a_review_link_opens_a_session_the_new_views_reads_accept(world, monkeypatch):  # noqa: F811
    _next(world)  # no Google sign-in configured: the review key alone
    request, page = world["request"], world["pages"]["proj"]
    assert request("proj", "proto/data/head.json")[0] == 403
    code, headers, _ = request("proj", "api/reviewer/session", method="POST", body={"key": page["key"], "name": "Reviewer"})
    assert code == 200
    cookie = "; ".join(v.split(";", 1)[0] for v in headers.get_all("Set-Cookie"))
    code, _, body = request("proj", "proto/data/head.json", cookie)
    assert code == 200 and json.loads(body).get("current") == "v1"
    code, _, body = request("proj", "api/identity", cookie)
    assert json.loads(body)["email"].startswith("reviewer:")  # unmasked: the session's own reviewer
    assert request("proj", "api/reviewer/session", method="POST", body={"key": "wrong", "name": "x"})[0] == 403
