"""8khz: a store read builds, serializes and compresses after the store lock, so other reads and agent writes
never wait for it, and every store it serves is one a writer committed."""
import http.client
import json
import threading
import time

import pytest

from agent_annotate import store, sync_server
from agent_annotate.categories import publish_plan_revision

AGENT = {"X-Annotate-Agent": "agent:test"}


def request(httpd, path, method="GET", payload=None, headers=None, timeout=20):
    connection = http.client.HTTPConnection(*httpd.server_address, timeout=timeout)
    try:
        connection.request(method, path, json.dumps(payload) if payload is not None else None, headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


@pytest.fixture(params=["json", "sqlite"])
def server(tmp_path, monkeypatch, request):
    root = tmp_path.resolve()
    card = {"id": "card", "anchor_id": "s:test", "version": "v1", "number": 1, "author": "agent:test",
            "status": "open", "text": "Choose", "replies": []}
    (root / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"s:test": [card]}, "archived": {}}))
    (root / "current.meta.json").write_text('{"current":"v1","history":[{"version":"v1"}]}')
    publish_plan_revision(root, "test", "<html><body>Plan</body></html>", title="Test")
    if request.param == "sqlite":
        store.import_page(root)
        assert store.backend(root) == "sqlite"
    handler = sync_server.make_handler(root, slug="page", bus_dir=root / "project", local_author="reviewer@example.test")
    httpd = sync_server.ReviewHTTPServer(("127.0.0.1", 0), handler)
    state_dir = root / "state"
    state_dir.mkdir()
    (state_dir / "project.json").write_text(json.dumps({"slugs": {}}))
    monkeypatch.setattr(sync_server, "STATE_DIR", state_dir)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


def _slow_builds(monkeypatch, seconds):
    """Every store build sleeps `seconds`; returns (started event, snapshots a build saw change under it)."""
    original = sync_server.AnnotateHandler._store_base
    started, changed = threading.Event(), []

    def slow(self, view, *args, **kwargs):
        hot = args[3] if len(args) > 3 else None  # (agent, meta, signature, hot)
        before = json.dumps(hot, sort_keys=True)
        started.set()
        time.sleep(seconds)
        out = original(self, view, *args, **kwargs)
        if json.dumps(hot, sort_keys=True) != before:
            changed.append(view)
        return out

    monkeypatch.setattr(sync_server.AnnotateHandler, "_store_base", slow)
    return started, changed


def test_reads_and_agent_writes_never_wait_for_a_store_build(server, monkeypatch):
    assert request(server, "/api/categories")[0] == 200
    started, changed = _slow_builds(monkeypatch, 1.0)
    page = {}
    reader = threading.Thread(target=lambda: page.update(answer=request(server, "/comments.json?view=page")))
    begin = time.monotonic()
    reader.start()
    assert started.wait(5)

    def timed(*args, **kwargs):
        t = time.monotonic()
        status, body = request(server, *args, **kwargs)
        return status, body, time.monotonic() - t

    status, _, took = timed("/api/categories")  # the same state: its cached answer
    assert status == 200 and took < .1, took
    status, body, took = timed("/api/comments/card/reply", "POST", {"text": "From the agent"}, AGENT)
    assert status in (200, 201) and took < .1, (took, body[:200])
    status, body, took = timed("/api/categories")  # a new state: built while the store build still sleeps
    assert status == 200 and took < .1, took
    assert reader.is_alive() and time.monotonic() - begin < 1.0  # all of the above overlapped the build
    reader.join(20)
    status, body = page["answer"]
    assert status == 200
    # It serves the state it took, before the reply (as main, where the reply waited for it); the next read has it.
    assert json.loads(body)["anchors"]["s:test"][0]["replies"] == []
    status, body = request(server, "/comments.json?view=page")
    assert [r["text"] for r in json.loads(body)["anchors"]["s:test"][0]["replies"]] == ["From the agent"]
    assert not changed


def test_store_reads_during_writes_are_committed_states_that_only_grow(server, monkeypatch):
    _, changed = _slow_builds(monkeypatch, .02)
    views = ("poll", "page", "poll")
    count, done, seen, errors = 40, threading.Event(), [[] for _ in views], []

    def write():
        try:
            for i in range(count):
                status, body = request(server, "/api/comments/card/reply", "POST", {"text": f"r{i}"}, AGENT)
                assert status in (200, 201), body[:200]
        except BaseException as exc:  # surfaced below
            errors.append(exc)
        finally:
            done.set()

    def read(view, lengths):
        try:
            while not done.is_set():
                status, body = request(server, f"/comments.json?view={view}")
                assert status == 200
                texts = [r.get("text") for r in json.loads(body)["anchors"]["s:test"][0]["replies"]]
                # Writes are sequential, so a committed state holds r0..rk exactly, in order.
                assert texts == [f"r{i}" for i in range(len(texts))], texts
                lengths.append(len(texts))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=write)] + [threading.Thread(target=read, args=a) for a in zip(views, seen)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors, errors
    assert not changed  # no reader's snapshot changed while it built
    for lengths in seen:
        assert lengths and lengths == sorted(lengths)  # what one tab sees only ever grows
    final = json.loads(request(server, "/comments.json?view=poll")[1])["anchors"]["s:test"][0]["replies"]
    assert [r["text"] for r in final] == [f"r{i}" for i in range(count)]
