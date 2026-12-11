"""xbbv, review of 3c23b3a: a write while the first body is printed reaches the next 226; one print worker per body."""
import http.client
import json
import threading
import time

import pytest
from test_poll_delta import IM, _store, get, patch
from test_poll_delta import page as page

from agent_annotate import sync_server

URL = "/comments.json?view=poll"


def post_reply(httpd, cid, text):
    conn = http.client.HTTPConnection(*httpd.server_address, timeout=5)
    try:
        conn.request("POST", f"/api/comments/{cid}/reply", json.dumps({"text": text}),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        assert response.status == 200, response.read()
        response.read()
    finally:
        conn.close()


def wait_for_print(httpd, etag):
    for _ in range(200):
        if etag in httpd.RequestHandlerClass._store_prints:
            return
        time.sleep(.01)
    raise AssertionError("Original ETag was never registered")


@pytest.mark.parametrize("quick_second_reply", [False, True])
def test_reply_during_first_background_print_reaches_next_delta(page, monkeypatch, quick_second_reply):
    root, httpd, _ = page
    store = _store()
    store["anchors"]["d:q1"][7]["agent_snapshot"] = {"id": "c7"}
    (root / "comments.json").write_text(json.dumps(store))
    entered = threading.Event()
    release = threading.Event()
    real_parts = sync_server._store_parts

    def wait_for_reply(store):
        entered.set()
        assert release.wait(10)
        return real_parts(store)

    monkeypatch.setattr(sync_server, "_store_parts", wait_for_reply)
    status, headers, original = get(httpd, URL)
    assert status == 200 and entered.wait(5)
    etag = headers["ETag"]
    assert not json.loads(original)["anchors"]["d:q1"][7]["replies"]
    try:
        post_reply(httpd, "c7", "Reply while printing")
        if quick_second_reply:
            post_reply(httpd, "c8", "A second change")
    finally:
        release.set()
    wait_for_print(httpd, etag)

    status, headers, patch_bytes = get(httpd, URL, {"If-None-Match": etag, "A-IM": IM})
    assert status == 226 and headers["ETag"] != etag
    status, full_headers, full = get(httpd, URL)
    assert status == 200 and headers["ETag"] == full_headers["ETag"]
    actual = patch(json.loads(original), json.loads(patch_bytes))
    expected = json.loads(full)
    if quick_second_reply:
        assert actual["anchors"]["d:q1"][8]["replies"] == expected["anchors"]["d:q1"][8]["replies"]
    assert actual["anchors"]["d:q1"][7]["replies"] == expected["anchors"]["d:q1"][7]["replies"], patch_bytes
    assert get(httpd, URL, {"If-None-Match": full_headers["ETag"], "A-IM": IM})[0] == 304


def test_restart_while_first_background_print_pending_uses_full_body(page, monkeypatch):
    _, httpd, restart = page
    entered = threading.Event()
    release = threading.Event()
    real_parts = sync_server._store_parts

    def wait_for_restart(store):
        entered.set()
        assert release.wait(10)
        return real_parts(store)

    monkeypatch.setattr(sync_server, "_store_parts", wait_for_restart)
    status, headers, _ = get(httpd, URL)
    assert status == 200 and entered.wait(5)
    try:
        new = restart()
        post_reply(new, "c7", "Reply after restart")
        assert headers["ETag"] not in new.RequestHandlerClass._store_prints
        status, _, body = get(new, URL, {"If-None-Match": headers["ETag"], "A-IM": IM})
        assert status == 200
        assert json.loads(body)["anchors"]["d:q1"][7]["replies"][0]["text"] == "Reply after restart"
    finally:
        release.set()
    wait_for_print(httpd, headers["ETag"])


def test_rereads_do_not_queue_duplicate_background_prints(page, monkeypatch):
    _, httpd, _ = page
    entered = threading.Event()
    release = threading.Event()
    real_parts = sync_server._store_parts

    def wait_for_reads(store):
        entered.set()
        assert release.wait(10)
        return real_parts(store)

    monkeypatch.setattr(sync_server, "_store_parts", wait_for_reads)
    status, headers, _ = get(httpd, URL)
    assert status == 200 and entered.wait(5)
    try:
        for _ in range(12):
            assert get(httpd, URL, {"If-None-Match": headers["ETag"], "A-IM": IM})[0] == 304
        expected = 1
        for _ in range(30):
            threads = [t for t in threading.enumerate() if "(_held_parts)" in t.name]
            if len(threads) >= 13:
                break
            time.sleep(.01)
        assert len(threads) == expected, f"{len(threads)} workers for one representation"
    finally:
        release.set()
