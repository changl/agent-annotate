"""xbbv: a store poll after a small change carries only the changed cards (226 IM Used), never the whole store."""
import gzip
import http.client
import json
import threading
import time

import pytest

from agent_annotate import sync_server

IM = "annotate-delta"

def _card(i, text="Card"):
    return {"id": f"c{i}", "anchor_id": "d:q1", "version": "v1", "number": i, "author": "agent:test",
            "status": "open", "text": f"{text} {i} – ünïcode", "replies": []}


def _store(cards=200, **changes):
    store = {"schema_version": 2, "anchors": {"d:q1": [_card(i) for i in range(cards)], "s:other": [_card(cards)]},
             "archived": {}}
    for i, text in changes.items():
        store["anchors"]["d:q1"][int(i[1:])]["text"] = text
    return store


def _start(root):
    handler = sync_server.make_handler(root, slug="page", bus_dir=root / "project", local_author="reviewer@example.test")
    httpd = sync_server.ReviewHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


@pytest.fixture
def page(tmp_path):
    root = tmp_path.resolve()
    (root / "comments.json").write_text(json.dumps(_store()))
    (root / "current.meta.json").write_text('{"current":"v1","history":[{"version":"v1"}]}')
    servers = [_start(root)]

    def restart():
        servers[0].shutdown()
        servers[0].server_close()
        servers.append(_start(root))
        return servers[-1]

    yield root, servers[0], restart
    servers[-1].shutdown()
    servers[-1].server_close()


def get(httpd, path, headers=None):
    conn = http.client.HTTPConnection(*httpd.server_address, timeout=5)
    try:
        conn.request("GET", path, headers={"Accept-Encoding": "gzip", **(headers or {})})
        r = conn.getresponse()
        body = r.read()
        return r.status, r.headers, gzip.decompress(body) if r.getheader("Content-Encoding") == "gzip" else body
    finally:
        conn.close()


def printed(httpd, etag):
    """Wait for a sent body's print, made after the send (off the read's own time)."""
    for _ in range(200):
        if etag in httpd.RequestHandlerClass._store_prints:
            return
        time.sleep(0.01)


def full(httpd, path):
    """A tab's full read, printed."""
    status, headers, body = get(httpd, path)
    printed(httpd, headers["ETag"])
    return status, headers, body


def patch(old, d):
    """shell.js patchStore, for checking what the server sends."""
    def apply(was, p, value):
        keys = p.get("keys") or [k for k in was if k not in set(p.get("del", []))] + [k for k in p["set"] if k not in was]
        return {k: value(k, p["set"][k], was.get(k)) if k in p["set"] else was[k] for k in keys}
    areas = d["areas"]
    return apply(old, {"keys": d["keys"], "set": {**d["set"], **areas}}, lambda k, v, was: v if k not in areas
                 else apply(was or {}, v, lambda _, items, before: [before[c] if isinstance(c, int) else c for c in items]))


@pytest.mark.parametrize("view", ["poll", "page"])
def test_a_poll_after_one_change_carries_only_that_card(page, view):
    root, httpd, _ = page
    url = f"/comments.json?view={view}"
    status, headers, first = full(httpd, url)
    assert status == 200
    before, etag = json.loads(first), headers["ETag"]
    (root / "comments.json").write_text(json.dumps(_store(c7="Answered")))
    status, headers, body = get(httpd, url, {"If-None-Match": etag, "A-IM": IM})
    whole_status, whole_headers, whole = get(httpd, url)
    assert (status, whole_status) == (226, 200)
    assert headers["IM"] == IM and "A-IM" in headers["Vary"]
    assert headers["ETag"] == whole_headers["ETag"] != etag  # the next poll validates against the whole body
    delta = json.loads(body)
    cards = [c for c in delta["areas"]["anchors"]["set"]["d:q1"] if not isinstance(c, int)]
    assert [c["text"] for c in cards] == ["Answered"] and list(delta["areas"]["anchors"]["set"]) == ["d:q1"]
    assert len(body) * 20 < len(whole)
    assert json.dumps(patch(before, delta)) == json.dumps(json.loads(whole))  # same keys, same order
    # Unchanged since: the usual 304.
    assert get(httpd, url, {"If-None-Match": headers["ETag"], "A-IM": IM})[0] == 304


def test_anchors_added_removed_and_reordered_patch_to_the_same_store(page):
    root, httpd, _ = page
    status, headers, first = full(httpd, "/comments.json?view=poll")
    store = _store()
    store["anchors"] = {"s:new": [_card(900)], **{k: v for k, v in store["anchors"].items() if k != "s:other"}}
    store["anchors"]["d:q1"].insert(0, store["anchors"]["d:q1"].pop())
    store["archived"] = {"s:other": [_card(200)]}
    (root / "comments.json").write_text(json.dumps(store))
    status, _, body = get(httpd, "/comments.json?view=poll", {"If-None-Match": headers["ETag"], "A-IM": IM})
    assert status == 226
    whole = get(httpd, "/comments.json?view=poll")[2]
    assert json.dumps(patch(json.loads(first), json.loads(body))) == json.dumps(json.loads(whole))


def test_the_whole_store_when_the_held_body_is_unknown_or_no_delta_is_asked(page):
    root, httpd, restart = page
    _, headers, _ = full(httpd, "/comments.json?view=poll")
    (root / "comments.json").write_text(json.dumps(_store(c3="Changed")))
    assert get(httpd, "/comments.json?view=poll", {"If-None-Match": headers["ETag"], "A-IM": IM})[0] == 226
    # A tab that does not ask for a delta (an older page) gets the whole store.
    assert get(httpd, "/comments.json?view=poll", {"If-None-Match": headers["ETag"]})[0] == 200
    # A cursor the server never sent, or one from before a restart, gets the whole store.
    assert get(httpd, "/comments.json?view=poll", {"If-None-Match": '"nope"', "A-IM": IM})[0] == 200
    httpd = restart()
    status, _, body = get(httpd, "/comments.json?view=poll", {"If-None-Match": headers["ETag"], "A-IM": IM})
    assert status == 200 and json.loads(body)["anchors"]["d:q1"][3]["text"] == "Changed"


def test_only_the_last_bodies_are_kept(page):
    root, httpd, _ = page
    _, headers, _ = full(httpd, "/comments.json?view=poll")
    for i in range(9):
        (root / "comments.json").write_text(json.dumps(_store(c1=f"Edit {i}")))
        status, sent, _ = get(httpd, "/comments.json?view=poll", {"If-None-Match": headers["ETag"], "A-IM": IM})
        assert status == (226 if i < 8 else 200), i  # the 8th body printed since pushes the first out
        printed(httpd, sent["ETag"])
    assert get(httpd, "/comments.json?view=poll", {"If-None-Match": headers["ETag"], "A-IM": IM})[0] == 200


def test_a_full_read_sends_the_same_body_and_prints_it_after(page, monkeypatch):
    # The first full read (History, Earlier feedback) costs what it did: no per-card work before the send.
    root, httpd, _ = page
    full(httpd, "/comments.json?view=page")  # the tab's first screen, printed: not this read's body
    sent = threading.Event()
    real = sync_server._store_parts
    monkeypatch.setattr(sync_server, "_store_parts", lambda store: (sent.wait(5), real(store))[1])
    started = time.monotonic()
    status, headers, body = get(httpd, "/comments.json?view=poll")  # answered while the print waits
    assert time.monotonic() - started < 3
    sent.set()
    assert status == 200 and json.loads(body)["anchors"]["d:q1"][7]["text"].startswith("Card 7")
    assert body == json.dumps(json.loads(body), ensure_ascii=False, separators=(",", ":")).encode()
    assert full(httpd, "/comments.json?view=poll")[1]["ETag"] in httpd.RequestHandlerClass._store_prints


@pytest.mark.parametrize("store", [
    _store(), {"schema_version": 2, "anchors": {}, "archived": {}},
    {"schema_version": 2, "anchors": {"a": "not a list"}, "archived": {"b": [{"x": "  \U0001f600 \"q\""}]}, "n": None},
])
def test_each_piece_is_exactly_its_json(store):
    dump = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode()  # noqa: E731
    parts = sync_server._store_parts(store)
    assert list(parts) == list(store)
    for key, piece in parts.items():
        if isinstance(piece, bytes):
            assert piece == dump(store[key])
        else:
            assert piece == {aid: [dump(c) for c in items] for aid, items in store[key].items()}
