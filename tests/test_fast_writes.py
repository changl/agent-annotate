"""Writes commit before slow delivery; poll validators preserve auth and state."""
import gzip
import hashlib
import http.client
import json
import mmap
import os
import threading
import time
import urllib.parse

import pytest

from agent_annotate import delivery, sync_server
from agent_annotate.categories import publish_plan_revision


def request(server, path, method="GET", payload=None, headers=None):
    connection = http.client.HTTPConnection(*server.server_address, timeout=3)
    try:
        connection.request(method, path, json.dumps(payload) if payload is not None else None, headers or {})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


@pytest.fixture
def server(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    comment = {"id": "card", "anchor_id": "s:test", "version": "v1", "number": 1,
               "author": "agent:test", "status": "open", "text": "Choose", "replies": [],
               "decision_request": {"prompt": "Choose", "options": [{"id": "a", "label": "A"}]}}
    (root / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"s:test": [comment]}, "archived": {}}))
    (root / "current.meta.json").write_text('{"current":"v1","history":[{"version":"v1"}]}')
    publish_plan_revision(root, "test", "<html><body>Plan</body></html>", title="Test")
    handler = sync_server.make_handler(root, slug="page", bus_dir=root / "project", local_author="reviewer@example.test")
    httpd = sync_server.ReviewHTTPServer(("127.0.0.1", 0), handler)
    record = {"slug_dir": str(root), "port": httpd.server_port, "owner_session": "test-owner",
              "owner_target": {"handle": "term_fake"}, "workspace_primary": True,
              "bus_file": str(root / "project/page.ndjson")}
    state_dir = root / "state"
    state_dir.mkdir()
    (state_dir / "project.json").write_text(json.dumps({"slugs": {"page": record}}))
    monkeypatch.setattr(sync_server, "STATE_DIR", state_dir)
    monkeypatch.setattr(delivery, "STATE_DIR", state_dir)
    from agent_annotate import cli
    monkeypatch.setattr(cli, "STATE_DIR", state_dir)
    started, release = threading.Event(), threading.Event()

    def slow_orca(*args):
        started.set()
        assert release.wait(3), "test must release fake Orca"
        return {"send": {"accepted": True}}

    monkeypatch.setattr(delivery, "_target_ready", lambda _: (True, ""))
    monkeypatch.setattr(delivery, "_orca", slow_orca)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd, root, started, release
    release.set()
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


def test_every_write_returns_while_orca_delivery_is_blocked(server):
    httpd, root, started, release = server
    status, _, body = request(httpd, "/api/comments", "POST", {"anchor_id": "s:test", "text": "First"})
    assert status == 201
    cid = json.loads(body)["id"]
    delivery_ids = set()
    for path in ("/api/push-session", "/api/rounds/submit", f"/api/comments/{cid}/push"):
        # First push starts a deliberately blocked delivery. All subsequent
        # writes, including another Send, must still return after durable save.
        begin = time.monotonic()
        status, _, body = request(httpd, path, "POST", {"note": "Round"})
        assert status == 200 and time.monotonic() - begin < .5
        delivery_ids.add(json.loads(body)["delivery_id"])
        assert started.wait(1)
        assert not release.is_set()
    calls = [("/api/comments", "POST", {"anchor_id": "s:test", "text": "Second"}),
             (f"/api/comments/{cid}/reply", "POST", {"text": "Reply"}),
             (f"/api/comments/{cid}", "PUT", {"text": "Edit"}),
             ("/api/read-state", "POST", {"items": [{"id": cid, "sig": "x"}]}),
             ("/api/seen", "POST", {"version": "v1"})]
    calls += [("/api/comments/card/decision", "POST", {"verdict": verdict, "text": "Note", "defer_push": True})
              for verdict in ("accept", "select", "reject", "comment")]
    for path, method, payload in calls:
        begin = time.monotonic()
        status, _, _ = request(httpd, path, method, payload)
        assert status in (200, 201) and time.monotonic() - begin < .5
    # Responses were not premature acknowledgements: actual records are on disk.
    rounds = [json.loads(line) for line in (root / "rounds.ndjson").read_text().splitlines()]
    assert delivery_ids == {r["id"] for r in rounds}
    assert '"event": "session_push"' in (root / "project/page.ndjson").read_text()
    assert json.loads((root / "comments.json").read_text())["anchors"]["s:test"][0]["decision"]["text"] == "Note"


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
def test_all_poll_routes_revalidate_and_invalidate_on_change(server, encoding):
    httpd, root, _, _ = server
    for path in ("/comments.json", "/api/read-state", "/api/categories", "/api/session-monitor", "/api/board", "/api/plans/test",
                 "/current.meta.json", "/api/delivery", "/api/history", "/api/project"):
        status, headers, body = request(httpd, path, headers={"Accept-Encoding": encoding})
        assert status == 200 and len(headers["ETag"]) == 66 and not headers["ETag"].startswith("W/")
        assert headers["ETag"] == '"' + hashlib.sha256(body).hexdigest() + '"'
        assert headers["Cache-Control"] == "private, no-cache"
        assert "Cookie" in headers["Vary"] and "Tailscale-User-Login" in headers["Vary"]
        status, cached, body = request(httpd, path, headers={"Accept-Encoding": encoding, "If-None-Match": headers["ETag"]})
        assert status == 304 and body == b""
        assert cached["ETag"] == headers["ETag"]
        assert cached["Cache-Control"] == headers["Cache-Control"]
        assert cached["X-Content-Type-Options"] == "nosniff"
    before = {path: request(httpd, path)[1]["ETag"] for path in ("/comments.json", "/api/categories", "/api/read-state", "/api/plans/test")}
    request(httpd, "/api/comments", "POST", {"anchor_id": "s:test", "text": "New activity"})
    request(httpd, "/api/read-state", "POST", {"items": [{"id": "card", "sig": "new"}]})
    publish_plan_revision(root, "test", "<html><body>Changed plan</body></html>")
    for path, etag in before.items():
        status, headers, _ = request(httpd, path, headers={"If-None-Match": etag})
        assert status == 200 and headers["ETag"] != etag


def test_categories_loads_the_comment_store_once_even_with_many_plans(server, monkeypatch):
    httpd, root, _, _ = server
    for n in range(15):
        publish_plan_revision(root, f"manual-{n}", "<html><body>Plan</body></html>", title="Manual")
    loads = []
    original = sync_server._load_v2_store

    def load(*args, **kwargs):
        loads.append(True)
        return original(*args, **kwargs)
    monkeypatch.setattr(sync_server, "_load_v2_store", load)
    status, _, body = request(httpd, "/api/categories")
    assert status == 200 and len(json.loads(body)["plans"]) == 16
    assert len(loads) == 1


def test_categories_revalidate_plan_and_topic_replacements_with_preserved_mtimes(server):
    httpd, root, _, _ = server
    meta = root / "plans/test/meta.json"
    topics = root / "plan-topics.json"
    topics.write_text('{"topics":[{"name":"Before","words":["test"]}]}')
    old_meta, old_topics = meta.stat(), topics.stat()
    _, first, body = request(httpd, "/api/categories")
    assert json.loads(body)["plans"][0]["current"] == "v1"
    assert json.loads(body)["plan_topics"] == ["Before"]

    publish_plan_revision(root, "test", "<h1>Next plan</h1>")
    os.utime(meta, ns=(old_meta.st_atime_ns, old_meta.st_mtime_ns))
    status, second, body = request(httpd, "/api/categories", headers={"If-None-Match": first["ETag"]})
    assert status == 200 and json.loads(body)["plans"][0]["current"] == "v2"

    replacement = root / "topics.tmp"
    replacement.write_text(topics.read_text().replace("Before", "Modern"))
    os.utime(replacement, ns=(old_topics.st_atime_ns, old_topics.st_mtime_ns))
    replacement.replace(topics)
    status, _, body = request(httpd, "/api/categories", headers={"If-None-Match": second["ETag"]})
    assert status == 200 and json.loads(body)["plan_topics"] == ["Modern"]


@pytest.mark.parametrize("target", ["plan", "topics"])
def test_categories_revalidate_same_stat_mapped_edits(server, monkeypatch, target):
    httpd, root, _, _ = server
    if target == "plan":
        path = root / "plans/test/meta.json"
        before, after = b'"title": "Test"', b'"title": "Next"'
    else:
        path = root / "plan-topics.json"
        path.write_bytes(b'{"topics":[{"name":"Before","words":["test"]}]}')
        before, after = b'"Before"', b'"Modern"'
    key = sync_server._file_key
    original_key = key(path)
    monkeypatch.setattr(sync_server, "_file_key", lambda candidate: original_key if candidate == path else key(candidate))
    _, headers, _ = request(httpd, "/api/categories")
    with path.open("r+b") as source, mmap.mmap(source.fileno(), 0) as mapped:
        assert before in mapped[:]
        mapped[:] = mapped[:].replace(before, after)
        status, _, body = request(httpd, "/api/categories", headers={"If-None-Match": headers["ETag"]})
    assert status == 200
    result = json.loads(body)
    if target == "plan":
        assert result["plans"][0]["title"] == "Next"
    else:
        assert result["plan_topics"] == ["Modern"]


def test_categories_answer_is_reused_until_an_input_changes(server, monkeypatch):
    httpd, root, _, _ = server
    from agent_annotate import categories
    counted = []
    original_counts = categories.category_counts
    monkeypatch.setattr(categories, "category_counts", lambda *a, **k: counted.append(1) or original_counts(*a, **k))
    first = request(httpd, "/api/categories")[2]
    assert request(httpd, "/api/categories")[2] == first and len(counted) == 1
    request(httpd, "/api/read-state", "POST", {"items": [{"id": "card", "sig": "seen"}]})
    request(httpd, "/api/categories")
    assert len(counted) == 2

    path = root / "current.meta.json"
    key = sync_server._file_key
    original_key = key(path)
    monkeypatch.setattr(sync_server, "_file_key", lambda candidate: original_key if candidate == path else key(candidate))
    before = json.loads(request(httpd, "/api/categories")[2])
    with path.open("r+b") as source, mmap.mmap(source.fileno(), 0) as mapped:
        mapped[:] = mapped[:].replace(b'"v1"', b'"v9"')  # the card's version is no longer published
        after = json.loads(request(httpd, "/api/categories")[2])
    assert after["categories"] != before["categories"]


def test_the_warm_up_rebuilds_categories_for_each_recent_reader(server, monkeypatch):
    httpd, root, _, _ = server
    from agent_annotate import categories
    readers = []
    original_counts = categories.category_counts
    monkeypatch.setattr(categories, "category_counts", lambda d, author, **k: readers.append(author) or original_counts(d, author, **k))
    tailnet = {"X-Annotate-Warm": sync_server._WARM_TOKEN, "X-Annotate-Warm-Author": "chang@example.test"}
    browser = {"Sec-Fetch-Site": "same-origin"}
    request(httpd, "/api/categories", headers=browser)
    request(httpd, "/api/categories", headers={**browser, **tailnet})
    request(httpd, "/api/categories", headers={**browser, **tailnet})
    request(httpd, "/api/categories", headers=browser)
    assert readers == ["reviewer@example.test", "chang@example.test"]  # a slot each: neither evicts the other
    forged = {**tailnet, "X-Annotate-Warm": "guess", "X-Annotate-Warm-Author": "someone@example.test"}
    request(httpd, "/api/categories", headers={**browser, **forged})
    assert "someone@example.test" not in readers and set(httpd.RequestHandlerClass._categories_answers) == {
        "reviewer@example.test", "chang@example.test"}

    stop = threading.Event()
    reader_list = lambda: list(httpd.RequestHandlerClass._categories_answers)  # noqa: E731
    warm = threading.Thread(target=sync_server._warm_after_change, args=(httpd.server_port, "", [root / "comments.json"], .05, stop),
                            kwargs={"readers": reader_list}, daemon=True)
    warm.start()
    try:
        readers.clear()
        assert request(httpd, "/api/comments", "POST", {"anchor_id": "s:test", "text": "Agent card"})[0] == 201
        deadline = time.monotonic() + 5
        while "chang@example.test" not in readers and time.monotonic() < deadline:
            time.sleep(.02)
        assert "chang@example.test" in readers  # rebuilt before the reviewer opens
        built = len(readers)
        request(httpd, "/api/categories", headers={**browser, **tailnet})
        assert len(readers) == built  # the reviewer's open finds it built
    finally:
        stop.set()
        warm.join(timeout=2)


def test_a_stamp_sees_a_change_past_the_hashed_prefix(tmp_path, monkeypatch):
    from agent_annotate import categories
    monkeypatch.setattr(categories, "MAX_PLAN_BYTES", 16)  # read-state.json has no cap; FLD's can pass 4 MB
    path = tmp_path / "read-state.json"
    path.write_text('{"reviewer": {"card": "seen-1"}}')
    before = sync_server._metadata_stamp(path)
    path.write_text('{"reviewer": {"card": "seen-2"}}')  # same prefix, same size: only a later byte differs
    assert sync_server._metadata_stamp(path) != before
    small = tmp_path / "plan.json"
    small.write_text("{}")
    assert sync_server._metadata_stamp(small) == hashlib.sha256(b"{}").digest()  # under the cap: content only


def test_reopening_the_same_version_appends_no_seen_event(server):
    httpd, root, _, _ = server
    for _ in range(3):
        assert request(httpd, "/api/seen", "POST", {"version": "v1"})[0] == 200
    events = [json.loads(line)["event"] for line in (root / "project/page.ndjson").read_text().splitlines()]
    assert events.count("seen_updated") == 1


def test_poll_projection_preserves_history_on_disk_and_reuses_encoded_bodies(server, monkeypatch):
    httpd, root, _, _ = server
    path = root / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["s:test"][0]["carry_history"] = [{"version": "v0", "text": "History " * 5000}]
    store["anchors"]["s:test"][0]["decision_history"] = [{"verdict": "reject"}]
    path.write_text(json.dumps(store))
    full = json.loads(request(httpd, "/comments.json")[2])
    status, headers, body = request(httpd, "/comments.json?view=poll")
    card = json.loads(body)["anchors"]["s:test"][0]
    assert status == 200 and "carry_history" not in card
    assert card["decision_history"] == [{"verdict": "reject"}]
    assert full["anchors"]["s:test"][0]["carry_history"]
    gzip_headers = {"Accept-Encoding": "gzip"}
    zipped = request(httpd, "/comments.json?view=poll", headers=gzip_headers)[1]
    with monkeypatch.context() as context:
        def unexpected(*args, **kwargs):
            raise AssertionError("unchanged poll must reuse the encoded representation")
        context.setattr(sync_server, "_load_v2_store", unexpected)
        context.setattr(sync_server.gzip, "compress", unexpected)
        assert request(httpd, "/comments.json?view=poll", headers={"If-None-Match": headers["ETag"]})[0] == 304
        assert request(httpd, "/comments.json?view=poll", headers={**gzip_headers, "If-None-Match": zipped["ETag"]})[0] == 304
    assert request(httpd, "/api/comments/card", "PUT", {"text": "Edited"})[0] == 200
    assert json.loads(path.read_text())["anchors"]["s:test"][0]["carry_history"]
    assert request(httpd, "/comments.json?view=poll", headers={"If-None-Match": headers["ETag"]})[0] == 200


def test_unchanged_full_polls_read_no_plan_files(server, monkeypatch):
    httpd, _, _, _ = server
    paths = []
    stamp = sync_server._metadata_stamp

    def count(path):
        paths.append(path)
        return stamp(path)

    # Both complete store representations are independent of plan-file metadata.
    urls = ("/comments.json", "/comments.json?view=poll")
    validators = {url: request(httpd, url)[1]["ETag"] for url in urls}
    mark = json.loads(request(httpd, "/comments.json?view=page")[2])["store_mark"]
    marked = {"X-Annotate-Store-Mark": mark}
    monkeypatch.setattr(sync_server, "_metadata_stamp", count)
    status, headers, body = request(httpd, urls[1], headers=marked)
    assert status == 200 and not json.loads(body).get("snapshot_expired")
    expired = request(httpd, urls[1], headers={"X-Annotate-Store-Mark": "unknown"})
    assert json.loads(expired[2])["snapshot_expired"]
    assert request(httpd, urls[1], headers={**marked, "If-None-Match": headers["ETag"]})[0] == 304
    for url in urls:
        assert request(httpd, url, headers={"If-None-Match": validators[url]})[0] == 304
    assert paths == []


def test_failed_write_cannot_poison_cached_snapshot(server, monkeypatch):
    httpd, root, _, _ = server
    path = root / "comments.json"
    before = path.read_bytes()
    status, headers, _ = request(httpd, "/comments.json")
    assert status == 200
    with monkeypatch.context() as context:
        def fail(*args, **kwargs):
            raise OSError("injected durable save failure")
        context.setattr(httpd.RequestHandlerClass, "_v2_save", fail)
        assert request(httpd, "/api/comments", "POST", {"anchor_id": "s:test", "text": "Uncommitted"})[0] == 500
    assert path.read_bytes() == before
    status, _, body = request(httpd, "/comments.json", headers={"If-None-Match": headers["ETag"]})
    assert status == 304 and body == b""
    assert "Uncommitted" not in request(httpd, "/comments.json")[2].decode()


def test_round_recovery_save_cannot_publish_later_uncommitted_mutations(server):
    httpd, root, _, _ = server
    path = root / "comments.json"
    store = json.loads(path.read_text())
    card = store["anchors"]["s:test"][0]
    decision = {"id": "recovered-vote", "verdict": "accept", "by": "reviewer@example.test",
                "ts": "2026-10-22T08:00:00Z", "round_pending": True}
    card["decision"] = decision
    store["anchors"]["s:test"] += [
        {**card, "id": "archived", "status": "archived", "decision": {**decision, "id": "archived-vote"}},
        {**card, "id": "pending", "decision": {**decision, "id": "pending-vote"}},
    ]
    path.write_text(json.dumps(store))
    (root / "rounds.ndjson").write_text(json.dumps({"id": "receipt", "ts": decision["ts"], "answers": [
        {"comment_id": card["id"], "decision_id": decision["id"], "by": decision["by"],
         "ts": decision["ts"], "verdict": decision["verdict"]}]}) + "\n")
    assert request(httpd, "/api/rounds/submit", "POST", {"version": "unknown"})[0] == 400
    saved = json.loads(path.read_text())
    assert not saved["anchors"]["s:test"][0]["decision"].get("round_pending")
    assert saved["anchors"]["s:test"][1]["decision"]["round_pending"] is True
    # Recovery was durable, but the rejected round's later edits were not.
    assert json.loads(request(httpd, "/comments.json")[2]) == saved


@pytest.mark.parametrize("replacement", ["in-place", "atomic", "recreated"])
def test_external_same_size_store_edits_invalidate_all_representations(server, replacement):
    httpd, root, _, _ = server
    path = root / "comments.json"
    variants = [(route, encoding) for route in ("/comments.json", "/comments.json?view=poll", "/comments.json?view=page")
                for encoding in ("identity", "gzip")]
    before = {(route, encoding): request(httpd, route, headers={"Accept-Encoding": encoding})[1]["ETag"]
              for route, encoding in variants}
    previous = path.stat()
    body = path.read_bytes().replace(b'"Choose"', b'"Newest"')
    assert len(body) == previous.st_size
    if replacement == "atomic":
        temporary = path.with_suffix(".new")
        temporary.write_bytes(body)
        os.utime(temporary, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        temporary.replace(path)
    else:
        if replacement == "recreated":
            path.unlink()
        path.write_bytes(body)
        os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    for route, encoding in variants:
        status, headers, _ = request(httpd, route, headers={"Accept-Encoding": encoding,
                                                         "If-None-Match": before[route, encoding]})
        assert status == 200 and headers["ETag"] != before[route, encoding]
    assert json.loads(request(httpd, "/comments.json")[2])["anchors"]["s:test"][0]["text"] == "Newest"


def test_encoded_store_cache_retains_only_current_representations(server):
    httpd, root, _, _ = server
    for index in range(8):
        assert request(httpd, "/api/comments/card", "PUT", {"text": f"Revision {index}"})[0] == 200
        for route in ("/comments.json", "/comments.json?view=poll", "/comments.json?view=page"):
            for encoding in ("identity", "gzip"):
                assert request(httpd, route, headers={"Accept-Encoding": encoding})[0] == 200
        cache = httpd.RequestHandlerClass._store_responses
        # ("page", False): the projected page store, reused when a tab sends a new mark.
        assert set(cache) == {"signature", ("page", False)} | {(view, zipped, False) for view in (None, "poll", "page")
                                                               for zipped in (False, True)}
        assert httpd.RequestHandlerClass._store_snapshot[0] == cache["signature"][0]


def test_poll_validators_never_bypass_review_key_authentication(server, monkeypatch):
    from agent_annotate import review_access

    httpd, root, _, _ = server
    state = root / "state/project.json"
    registry = json.loads(state.read_text())
    registry["slugs"]["page"].update(transport="funnel", url="https://review.example.ts.net/")
    state.write_text(json.dumps(registry))
    key = review_access.ensure_key(root)
    first = review_access.issue_cookie(root, key, "First reviewer")
    second = review_access.issue_cookie(root, key, "Second reviewer")
    headers = {"Host": "review.example.ts.net", "Cookie": review_access.cookie_name(root) + "=" + first}
    for route in ("/comments.json", "/comments.json?view=poll", "/comments.json?view=page", "/api/categories", "/api/read-state",
                  "/api/session-monitor", "/api/board", "/api/plans/test", "/current.meta.json",
                  "/api/delivery", "/api/history", "/api/project"):
        status, cached, _ = request(httpd, route, headers=headers)
        assert status == 200
        anonymous = {"Host": headers["Host"], "If-None-Match": cached["ETag"]}
        assert request(httpd, route, headers=anonymous)[0] == 403
        assert request(httpd, route, headers={**headers, "If-None-Match": cached["ETag"]})[0] == 304
    cached = request(httpd, "/api/read-state", headers=headers)[1]
    status, changed, body = request(httpd, "/api/read-state", headers={
        **headers, "Cookie": review_access.cookie_name(root) + "=" + second, "If-None-Match": cached["ETag"]})
    assert status == 200 and changed["ETag"] != cached["ETag"]
    assert json.loads(body)["author"] == review_access.identity(root, review_access.cookie_name(root) + "=" + second)[0]
    monkeypatch.setattr(httpd.RequestHandlerClass, "_project_payload", lambda self: {
        "name": self._identity()["name"], "modules": []})
    cached = request(httpd, "/current.meta.json", headers=headers)[1]
    status, changed, body = request(httpd, "/current.meta.json", headers={
        **headers, "Cookie": review_access.cookie_name(root) + "=" + second, "If-None-Match": cached["ETag"]})
    assert status == 200 and changed["ETag"] != cached["ETag"]
    assert json.loads(body)["project_info"]["name"] == "Second reviewer"
    assert request(httpd, "/current.meta.json", headers={**headers, "If-None-Match": cached["ETag"]})[0] == 304
    review_access._key_path(root).unlink()
    review_access.ensure_key(root)
    assert request(httpd, "/current.meta.json", headers={**headers, "If-None-Match": cached["ETag"]})[0] == 403


def test_the_page_gets_the_names_of_older_versions_and_an_older_tab_the_whole_list(server, monkeypatch):
    httpd, root, _, _ = server
    monkeypatch.setattr(httpd.RequestHandlerClass, "_project_payload", lambda self: {"name": "Page", "modules": []})
    path = root / "current.meta.json"
    page = "/current.meta.json?view=page"

    def read(url, n=None, **change):
        if n is not None:
            history = [{"version": f"v{i}", "ts": f"2026-12-01T00:{i % 60:02d}:00Z", "label": f"Label {i}"} for i in range(n)]
            history[3]["fixes"] = "v2"
            path.write_text(json.dumps({"current": f"v{n - 1}", "history": history, "content_stamps": {"v1": {"whole": "a"}}, **change}))
        return json.loads(request(httpd, url)[2])

    # As many as History lists at first: one answer for both.
    assert read(page, 20) == read("/current.meta.json") and "history_mark" not in read(page)
    short, whole = read(page, 21), read("/current.meta.json")
    assert short["history"] == [{"version": f"v{i}", **({"fixes": "v2"} if i == 3 else {})} for i in range(20)] + [whole["history"][-1]]
    assert short["history_short"] and "content_stamps" not in short
    assert whole["content_stamps"] and whole["history"][1]["label"] == "Label 1" and "history_short" not in whole
    # The mark is one for both, and changes with anything in the list, also what the short one leaves out.
    assert short["history_mark"] == whole["history_mark"]
    assert {k: v for k, v in short.items() if k not in ("history", "history_short")} == {
        k: v for k, v in whole.items() if k not in ("history", "content_stamps")}
    path.write_text(path.read_text().replace("Label 1\"", "Another\""))
    assert read(page)["history_mark"] == read("/current.meta.json")["history_mark"] != short["history_mark"]
    # Of the content stamps the page has a mark of their own.
    one = read(page)
    path.write_text(path.read_text().replace('"whole": "a"', '"whole": "b"'))
    two = read(page)
    assert two["stamps_mark"] == read("/current.meta.json")["stamps_mark"] != one["stamps_mark"] and two["history_mark"] == one["history_mark"]
    # The latest is the published one, wherever it stands, or the last.
    assert [h["version"] for h in read(page, 30, current="v7")["history"] if "label" in h] == ["v7"]
    assert [h["version"] for h in read(page, 30, current=None)["history"] if "label" in h] == ["v29"]


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
def test_meta_cache_tracks_file_and_all_injected_inputs(server, monkeypatch, encoding):
    httpd, root, _, _ = server
    handler = httpd.RequestHandlerClass
    # Keep name resolution out of this probe so re-reading/re-encoding the large
    # metadata itself can fail loudly while small live inputs are still read.
    project = {"name": "Page", "modules": []}
    monkeypatch.setattr(handler, "_project_payload", lambda self: dict(project))
    latest = {"latest": None}
    monkeypatch.setattr(delivery, "delivery_status", lambda *args: dict(latest))
    path = root / "current.meta.json"
    meta = json.loads(path.read_text())
    meta["padding"] = "Large history " * 10000
    path.write_text(json.dumps(meta))
    headers = {"Accept-Encoding": encoding}
    status, first, body = request(httpd, "/current.meta.json", headers=headers)
    assert status == 200
    assert first["ETag"] == '"' + hashlib.sha256(body).hexdigest() + '"'
    with monkeypatch.context() as context:
        original_dumps = json.dumps
        original_read = type(path).read_text

        def dumps(value, *args, **kwargs):
            assert not isinstance(value, dict) or "padding" not in value, "must reuse encoded meta body"
            return original_dumps(value, *args, **kwargs)

        def read(self, *args, **kwargs):
            assert self != path, "must reuse parsed meta"
            return original_read(self, *args, **kwargs)

        context.setattr(sync_server.json, "dumps", dumps)
        context.setattr(type(path), "read_text", read)
        context.setattr(sync_server.gzip, "compress", lambda *args, **kwargs: pytest.fail("must reuse compressed meta"))
        assert request(httpd, "/current.meta.json", headers={**headers, "If-None-Match": first["ETag"]})[::2] == (304, b"")
    etag = first["ETag"]

    def changed():
        nonlocal etag
        status, response, body = request(httpd, "/current.meta.json", headers={**headers, "If-None-Match": etag})
        assert status == 200 and response["ETag"] != etag
        assert response["ETag"] == '"' + hashlib.sha256(body).hexdigest() + '"'
        etag = response["ETag"]
        return json.loads(gzip.decompress(body) if response.get("Content-Encoding") == "gzip" else body)

    latest["latest"] = {"id": "round", "state": "acknowledged"}
    assert changed()["delivery_status"] == latest
    project["modules"] = ["library"]
    assert changed()["project_info"] == project
    state_path = root / "state/project.json"
    registry = json.loads(state_path.read_text())
    registry["slugs"]["page"]["owner_target"]["terminal_name"] = "Renamed terminal"
    state_path.write_text(json.dumps(registry))
    owner = changed()["owner"]
    assert owner["terminal_name"] == "Renamed terminal" and "target" not in owner
    # An atomic replacement, even preserving mtime and size, invalidates by inode/ctime.
    original_stat = path.stat()
    replacement = path.with_suffix(".replacement")
    replacement.write_text(path.read_text().replace('"v1"', '"v2"'))
    os.utime(replacement, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    replacement.replace(path)
    assert changed()["current"] == "v2"
    for i in range(10):
        latest["latest"]["id"] = str(i)
        changed()
        assert len(handler._meta_responses) <= 4
    assert "target" not in request(httpd, "/current.meta.json")[2].decode().split('"owner":', 1)[1]
    path.write_text("{broken json")
    fallback = changed()
    assert fallback["project_info"] == project and fallback["delivery_status"] == latest
    path.unlink()
    assert changed()["current"] == "v1"


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
def test_meta_cache_detects_mapped_edits_without_stat_changes(server, encoding):
    httpd, root, _, _ = server
    path = root / "current.meta.json"
    path.write_text(json.dumps({"current": "v1", "history": [], "padding": "metadata " * 1000}))
    headers = {"Accept-Encoding": encoding}
    with path.open("r+b") as source, mmap.mmap(source.fileno(), 0) as mapped:
        offset = mapped.find(b"v1")
        mapped[offset:offset + 2] = b"v2"
        first = request(httpd, "/current.meta.json", headers=headers)[1]
        before = path.stat()
        mapped[offset:offset + 2] = b"v3"
        after = path.stat()
        assert (before.st_mtime_ns, before.st_ctime_ns) == (after.st_mtime_ns, after.st_ctime_ns)
        status, response, body = request(httpd, "/current.meta.json", headers={**headers, "If-None-Match": first["ETag"]})
        assert status == 200 and response["ETag"] != first["ETag"]
        assert json.loads(gzip.decompress(body) if response.get("Content-Encoding") == "gzip" else body)["current"] == "v3"


@pytest.mark.parametrize("raw", ["[]", "null", '"metadata"', "42"])
def test_non_object_meta_keeps_live_summaries(server, raw):
    httpd, root, _, _ = server
    (root / "current.meta.json").write_text(raw)
    status, headers, body = request(httpd, "/current.meta.json")
    meta = json.loads(body)
    assert status == 200 and meta["project_info"]["name"] == meta["name"]
    assert meta["delivery_status"] == {"latest": None}
    assert meta["owner"]["owner_session"] == "test-owner"
    assert request(httpd, "/current.meta.json", headers={"If-None-Match": headers["ETag"]})[0] == 304


@pytest.mark.parametrize("raw", [{"s:test": [{"text": "Old map"}]}, [{"sectionId": "s:test", "text": "Old list"}]])
def test_removed_store_formats_are_refused_without_changing_the_file(tmp_path, raw):
    path = tmp_path / "comments.json"
    path.write_text(json.dumps(raw))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="schema_version 2"):
        sync_server._load_v2_store(path)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_a_change_rebuilds_what_the_next_open_reads_as_a_browser_read(server, monkeypatch):
    httpd, root, _, _ = server
    handler = httpd.RequestHandlerClass
    seen = []
    original = handler.do_GET

    def record(self):
        seen.append((self.path, self._agent_reader()))
        return original(self)

    def wait_for(n):
        deadline = time.monotonic() + 5
        while len(seen) < n and time.monotonic() < deadline:
            time.sleep(.02)

    monkeypatch.setattr(handler, "do_GET", record)
    stop = threading.Event()
    watched = [root / "comments.json", root / "current.meta.json"]
    warm = threading.Thread(target=sync_server._warm_after_change, args=(httpd.server_port, "", watched, .05, stop), daemon=True)
    warm.start()
    try:
        round_ = [(route, False) for route in sync_server._WARM_ROUTES]
        time.sleep(.3)
        assert seen == []  # not at start (tabs open before a restart keep an expired mark), nor while unchanged
        assert request(httpd, "/api/comments", "POST", {"anchor_id": "s:test", "text": "Agent card"})[0] == 201
        wait_for(3)
        time.sleep(.3)
        assert seen == round_
    finally:
        stop.set()
        warm.join(timeout=2)


def test_a_page_poll_restamps_only_the_items_that_changed(server, monkeypatch):
    httpd, _, _, _ = server
    assert request(httpd, "/api/comments", "POST", {"anchor_id": "s:test", "text": "Second"})[0] == 201
    first = json.loads(request(httpd, "/comments.json?view=page")[2])
    stamped, original = [], sync_server._item_stamp
    monkeypatch.setattr(sync_server, "_item_stamp", lambda area, anchor, c: stamped.append(c["id"]) or original(area, anchor, c))
    assert request(httpd, "/api/comments/card", "PUT", {"text": "Edited"})[0] == 200
    after = json.loads(request(httpd, "/comments.json?view=page")[2])
    assert stamped == ["card"] and after["store_mark"] != first["store_mark"]
    marked = json.loads(request(httpd, "/comments.json?view=page", headers={"X-Annotate-Store-Mark": first["store_mark"]})[2])
    assert marked["changed_after"] == ["card"]


POLL_READS = ("./comments.json?view=page", "./api/read-state", "./api/categories", "./api/session-monitor",
              "./api/project", "./current.meta.json", "./api/delivery")


def _poll(httpd, etag=None):
    headers = {"Accept-Encoding": "gzip", **({"If-None-Match": etag} if etag else {})}
    status, got, body = request(httpd, "/api/poll?" + urllib.parse.urlencode([("u", url) for url in POLL_READS]), headers=headers)
    if body and got.get("Content-Encoding") == "gzip":
        body = gzip.decompress(body)
    return status, got, body


def test_one_poll_answers_each_reads_etag_stamping_each_plan_once(server, monkeypatch):
    httpd, root, _, _ = server
    for n in range(5):
        publish_plan_revision(root, f"more-{n}", "<html><body>Plan</body></html>", title="More")
    status, headers, body = _poll(httpd)
    etags = json.loads(body)["etags"]
    assert status == 200 and headers["Cache-Control"] == "private, no-cache"
    for url in POLL_READS:  # the old reads answer as before, with the ETag the poll gave
        assert request(httpd, url[1:], headers={"Accept-Encoding": "gzip"})[1]["ETag"] == etags[url]
    stamped, original = [], sync_server._take_metadata_stamp
    monkeypatch.setattr(sync_server, "_take_metadata_stamp", lambda path: stamped.append(path) or original(path))
    status, _, body = _poll(httpd, headers["ETag"])
    assert status == 304 and body == b""
    plans = [path for path in stamped if path.name == "meta.json" and path.parent.parent.name == "plans"]
    assert len(plans) == len(set(plans)) == 6, plans  # an unchanged poll: each plan meta hashed once

    meta = root / "plans/test/meta.json"
    key, same = sync_server._file_key, sync_server._file_key(meta)
    monkeypatch.setattr(sync_server, "_file_key", lambda path: same if path == meta else key(path))
    with meta.open("r+b") as source, mmap.mmap(source.fileno(), 0) as mapped:
        mapped[:] = mapped[:].replace(b'"title": "Test"', b'"title": "Next"')
        status, _, body = _poll(httpd, headers["ETag"])
    assert status == 200 and json.loads(body)["etags"]["./api/categories"] != etags["./api/categories"]


def test_a_poll_names_no_etag_for_what_is_not_a_poll_read(server):
    httpd, _, _, _ = server
    query = urllib.parse.urlencode([("u", u) for u in ("./api/categories", "./api/poll", "./../comments.json", "/api/project")])
    etags = json.loads(request(httpd, "/api/poll?" + query)[2])["etags"]
    assert etags.pop("./api/categories") and set(etags.values()) == {None}


def test_a_read_mark_answers_the_counts_as_categories_does(server):
    httpd, _, _, _ = server
    status, mark, body = request(httpd, "/api/read-state?counts=1", "POST", {"items": [{"id": "card", "sig": "seen"}]})
    _, read, counts = request(httpd, "/api/categories")
    assert status == 200 and body == counts and mark["ETag"] == read["ETag"]  # the page skips the categories read
    plain = json.loads(request(httpd, "/api/read-state", "POST", {"items": [{"id": "card", "sig": "again"}]})[2])
    assert "categories" not in plain
