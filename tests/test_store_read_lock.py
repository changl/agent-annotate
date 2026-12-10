"""8khz: a store read builds, serializes and compresses after the store lock, so other reads and agent writes
never wait for it, and every store it serves is one a writer committed."""
import http.client
import json
import threading
import time

import pytest

from agent_annotate import categories, copy_state, store, sync_server
from agent_annotate.categories import publish_plan_revision, save_findings_sets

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
    other = {**card, "id": "other", "anchor_id": "s:other", "number": 2}
    (root / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"s:test": [card], "s:other": [other]},
                                                    "archived": {}}))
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


def _gate(monkeypatch, owner, name, when, after=False):
    """The first call of owner.<name> for which when(self or first arg) holds stops until `release`, before it
    runs (or `after`); (entered, release)."""
    entered, release = threading.Event(), threading.Event()
    original = getattr(owner, name)

    def gated(*args, **kwargs):
        if not (when(*args[:1]) and not entered.is_set()):
            return original(*args, **kwargs)
        value = original(*args, **kwargs) if after else None
        entered.set()
        assert release.wait(10)
        return value if after else original(*args, **kwargs)

    monkeypatch.setattr(owner, name, gated)
    return entered, release


def _in_background(*args, **kwargs):
    """request(*args) on a thread: (thread, {"answer": (status, body)} once done)."""
    out = {}
    thread = threading.Thread(target=lambda: out.update(answer=request(*args, **kwargs)))
    thread.start()
    return thread, out


def _reply(server, card, text):
    status, body = request(server, f"/api/comments/{card}/reply", "POST", {"text": text}, AGENT)
    assert status in (200, 201), body[:200]


def test_a_superseded_poll_never_rewinds_the_card_marks(server, monkeypatch):
    """A poll of an older state reaching the card marks after a newer page read leaves the newer revision
    active: a later poll since that page read lists only what changed after it, as on main."""
    page_a = json.loads(request(server, "/comments.json?view=page")[1])
    entered, release = _gate(monkeypatch, server.RequestHandlerClass, "_store_cards",
                             lambda self: self.headers.get("X-Test-Gate"))
    poll, old = _in_background(server, "/comments.json?view=poll",
                               headers={"X-Annotate-Store-Mark": page_a["store_mark"], "X-Test-Gate": "1"})
    try:
        assert entered.wait(5)
        _reply(server, "card", "to card")
        page_b = json.loads(request(server, "/comments.json?view=page")[1])
    finally:
        release.set()
        poll.join(20)
    assert old["answer"][0] == 200 and page_b["store_mark"] != page_a["store_mark"]
    _reply(server, "other", "to other")
    status, body = request(server, "/comments.json?view=poll", headers={"X-Annotate-Store-Mark": page_b["store_mark"]})
    assert status == 200 and json.loads(body).get("changed_after") == ["other"]


def test_a_newer_state_never_waits_on_an_older_build(server, monkeypatch):
    """A page read that takes a newer committed state builds it; an older state's build in flight never holds it."""
    entered, release = _gate(monkeypatch, server.RequestHandlerClass, "_store_base",
                             lambda self: self.headers.get("X-Test-Gate"))
    reader, _ = _in_background(server, "/comments.json?view=page", headers={"X-Test-Gate": "1"})
    try:
        assert entered.wait(5)
        _reply(server, "card", "From the agent")
        begin = time.monotonic()
        status, body = request(server, "/comments.json?view=page", timeout=5)
        took = time.monotonic() - begin
    finally:
        release.set()
        reader.join(20)
    assert status == 200 and took < 1, took
    assert [r["text"] for r in json.loads(body)["anchors"]["s:test"][0]["replies"]] == ["From the agent"]


def _categories_seen(monkeypatch, handler):
    """(plan title, findings label) of every categories answer the server builds a body for, poll ETags too."""
    seen, respond = [], handler._respond

    def capture(self, status, body, *args, **kwargs):
        if self.path.partition("?")[0].endswith("/api/categories") and status == 200:
            value = json.loads(body)
            seen.append((value["plans"][0]["title"], value["findings_sets"][0]["label"]))
        return respond(self, status, body, *args, **kwargs)

    monkeypatch.setattr(handler, "_respond", capture)
    return seen


def test_a_categories_poll_never_mixes_two_states(server, monkeypatch):
    """Plans and Findings change in one transaction while a poll's categories answer is being made: the answer
    has both old or both new (its two looks at the files are never one memo's)."""
    root = server.RequestHandlerClass.artifact_dir
    save_findings_sets(root, [{"id": "test", "label": "Test"}])  # the plan's title, so a whole state reads as a pair
    seen = _categories_seen(monkeypatch, server.RequestHandlerClass)
    entered, release = _gate(monkeypatch, categories, "list_plans", lambda *_: True, after=True)

    def change_both():
        with store.transaction(root):
            publish_plan_revision(root, "test", "<html>After</html>", title="After")
            save_findings_sets(root, [{"id": "test", "label": "After"}])

    poll, answer = _in_background(server, "/api/poll?u=./api/categories")
    try:
        assert entered.wait(5)
        writer = threading.Thread(target=change_both)
        writer.start()
        time.sleep(.3)  # bf4f9d5: the write commits here, under the poll's build
    finally:
        release.set()
        poll.join(20)
    writer.join(20)
    assert answer["answer"][0] == 200 and request(server, "/api/categories")[0] == 200
    assert seen and all(plan == label for plan, label in seen), seen
    assert seen[-1] == ("After", "After")


def test_a_poll_sees_a_write_between_two_of_its_reads(server, monkeypatch):
    """The page read stamps every plan; a write commits; the categories read of the same poll stamps them again,
    so its cached Plans list (named by the old stamps) is not taken with the new Findings."""
    root = server.RequestHandlerClass.artifact_dir
    save_findings_sets(root, [{"id": "test", "label": "Test"}])
    assert request(server, "/api/categories")[0] == 200  # the Plans list cached under today's stamps
    seen = _categories_seen(monkeypatch, server.RequestHandlerClass)
    entered, release = _gate(monkeypatch, server.RequestHandlerClass, "_get_categories", lambda self: True)

    def change_both():
        with store.transaction(root):
            publish_plan_revision(root, "test", "<html>After</html>", title="After")
            save_findings_sets(root, [{"id": "test", "label": "After"}])

    poll, answer = _in_background(server, "/api/poll?u=./comments.json?view%3Dpage&u=./api/categories")
    try:
        assert entered.wait(5)
        change_both()
    finally:
        release.set()
        poll.join(20)
    assert answer["answer"][0] == 200 and seen == [("After", "After")], seen


def test_a_categories_answer_never_holds_uncommitted_bytes(server, monkeypatch):
    """A transaction that changes categories.json and puts its bytes back before committing: no answer, served
    or cached, has the bytes in between."""
    root = server.RequestHandlerClass.artifact_dir
    save_findings_sets(root, [{"id": "test", "label": "Before"}])
    original_bytes = (root / "categories.json").read_bytes()
    entered, changed, loaded, restored = (threading.Event() for _ in range(4))
    load = categories.load_categories

    def gated(*args, **kwargs):
        if loaded.is_set():
            return load(*args, **kwargs)
        entered.set()
        changed.wait(.5)  # bf4f9d5: the write below changes the file now; here it waits for this read's store lock
        value = load(*args, **kwargs)
        loaded.set()
        restored.wait(.5)
        return value

    def change_and_restore():
        with store.transaction(root):
            save_findings_sets(root, [{"id": "test", "label": "Transient"}])
            changed.set()
            loaded.wait(5)
            store.write_bytes(root / "categories.json", original_bytes)
        restored.set()

    monkeypatch.setattr(categories, "load_categories", gated)
    reader, first = _in_background(server, "/api/categories")
    assert entered.wait(5)
    writer = threading.Thread(target=change_and_restore)
    writer.start()
    reader.join(20)
    writer.join(20)
    second = request(server, "/api/categories")
    labels = [json.loads(body)["findings_sets"][0]["label"] for _, body in (first["answer"], second)]
    assert labels == ["Before", "Before"]


def test_a_plan_body_restored_alone_reaches_the_page_view(server):
    """The page view's cached answer misses when a Plan's current body (its question anchors) changes alone."""
    root = server.RequestHandlerClass.artifact_dir
    publish_plan_revision(root, "test", "<html>Second version</html>")
    question = {"id": "prior", "number": 3, "anchor_id": "s:plan", "version": "v1", "author": "agent:test",
                "doc": "plan:test", "category": "plans", "status": "resolved_in_version",
                "decision_request": {"prompt": "Question?"}, "decision": {"verdict": "approve"}, "text": "Older question"}
    with store.transaction(root) as tx:
        tx.comments["anchors"]["s:plan"] = [question]
    assert "s:plan" not in json.loads(request(server, "/comments.json?view=page")[1])["anchors"]
    with store.transaction(root):  # the body alone: as a restore brings back a version with a question card
        store.write_bytes(root / "plans/test/versions/v2.html", b'<div class="card" data-anchor-id="s:plan"></div>')
    assert json.loads(request(server, "/comments.json?view=page")[1])["anchors"].get("s:plan")


def test_a_categories_answer_is_one_state_of_sidecars_written_without_the_store_lock(server, monkeypatch):
    """The Library (copy.json: the CLI import takes only its own lock) and then the Findings (categories.json: its
    own file lock on JSON) change while an answer reads them: it has a pair that was on disk, never the Library
    from before with the Findings from after (review 2, sidecar-torn)."""
    from agent_annotate.copy_state import save_copy
    root = server.RequestHandlerClass.artifact_dir

    def library(label):
        return {"blocks": [], "groups": [{"id": "test", "label": label}]}

    save_copy(root, library("Before"))
    save_findings_sets(root, [{"id": "test", "label": "Before"}])
    entered, release = _gate(monkeypatch, categories, "load_categories", lambda *_: True)

    def write():
        save_copy(root, library("After"))
        save_findings_sets(root, [{"id": "test", "label": "After"}])  # SQLite: waits for the read's store lock

    reader, first = _in_background(server, "/api/categories")
    writer = threading.Thread(target=write)
    try:
        assert entered.wait(5)
        writer.start()
        writer.join(.5)
    finally:
        release.set()
        reader.join(20)
    writer.join(20)
    pairs = [(value["library"]["groups"][0]["label"], value["findings_sets"][0]["label"])
             for value in (json.loads(first["answer"][1]), json.loads(request(server, "/api/categories")[1]))]
    assert pairs[0] in {("Before", "Before"), ("After", "Before"), ("After", "After")}, pairs
    assert pairs[1] == ("After", "After")


def test_a_steady_library_writer_never_holds_an_agent_write_behind_the_counts(server, monkeypatch):
    """Every categories read finds the Library replaced under it (review 3, steady-writer): it reads again a bounded
    number of times, letting go of the store lock between reads, so an agent note never waits for them; after the
    last it answers what it read under the lock, as main does."""
    load, reads, entered = copy_state.load_copy, [], threading.Event()

    def replaced(directory):
        reads.append(1)
        if len(reads) <= 20:  # a new file, as save_copy writes; the writer stops at last (else 26f7e833 never answers)
            store.write_bytes(directory / "copy.json", json.dumps(
                {"schema_version": 1, "blocks": [], "groups": [{"id": "test", "label": f"L{len(reads)}"}]}).encode())
        entered.set()
        time.sleep(.05)  # still being read
        return load(directory)

    monkeypatch.setattr(copy_state, "load_copy", replaced)
    reader, answer = _in_background(server, "/api/categories")
    try:
        assert entered.wait(5)
        begin = time.monotonic()
        _reply(server, "card", "From the agent")
        took = time.monotonic() - begin
    finally:
        reader.join(20)
    assert took < .4, took
    assert answer["answer"][0] == 200 and len(reads) == sync_server._CATEGORY_TRIES + 1, len(reads)


def _plan_body_restored(root, label):
    with store.transaction(root):  # the body alone: the store and its seq stay, the page view's projection changes
        store.write_bytes(root / "plans/test/versions/v2.html", f'<div class="card" data-anchor-id="s:{label}"></div>'.encode())


# A change to state `label`, the route, its handler method, and the build an older read stops in.
_ORDERED = {
    "page": (_plan_body_restored, "/comments.json?view=page", "_v2_get_store", lambda handler: (handler, "_store_base")),
    "categories": (lambda root, label: copy_state.save_copy(root, {"blocks": [], "groups": [{"id": "test", "label": label}]}),
                   "/api/categories", "_get_categories", lambda handler: (handler, "_categories_built")),
    "meta": (lambda root, label: store.update_meta(root, lambda meta: meta.update(scratch=label)),
             "/current.meta.json", "_v2_get_meta", lambda handler: (sync_server.gzip, "compress")),
}


@pytest.mark.parametrize("route", sorted(_ORDERED))
def test_an_older_read_finishing_last_never_replaces_a_newer_cached_answer(server, monkeypatch, route):
    """An older read stops in its build while a newer state is read and cached; when the older one finishes it is
    only served: the next read of the newer state is still answered from the cache (review 3, cache-order)."""
    handler = server.RequestHandlerClass
    root = handler.artifact_dir
    change, path, entry, built = _ORDERED[route]
    publish_plan_revision(root, "test", "<html>Second version</html>")
    with store.transaction(root) as tx:  # a Plan question, so the page view reads that Plan's body
        tx.comments["anchors"]["s:plan"] = [{"id": "prior", "number": 3, "anchor_id": "s:plan", "version": "v1",
                                             "author": "agent:test", "doc": "plan:test", "category": "plans",
                                             "status": "open", "text": "Question"}]
    zipped = {"Accept-Encoding": "gzip"}
    assert request(server, path, headers=zipped)[0] == 200
    local, entered, release, builds = threading.local(), threading.Event(), threading.Event(), []
    top, (owner, name) = getattr(handler, entry), built(handler)
    build = getattr(owner, name)

    def routed(self, *args, **kwargs):
        local.older = bool(self.headers.get("X-Test-Gate"))
        try:
            return top(self, *args, **kwargs)
        finally:
            local.older = False

    def stopped(*args, **kwargs):
        if getattr(local, "older", False):
            entered.set()
            assert release.wait(10)
        else:
            builds.append(1)
        return build(*args, **kwargs)

    monkeypatch.setattr(handler, entry, routed)
    monkeypatch.setattr(owner, name, stopped)
    change(root, "Before")
    older, answer = _in_background(server, path, headers={**zipped, "X-Test-Gate": "1"})
    try:
        assert entered.wait(5)
        change(root, "After")
        assert request(server, path, headers=zipped)[0] == 200  # the newer state, built and cached
    finally:
        release.set()
        older.join(20)
    assert answer["answer"][0] == 200
    builds.clear()
    assert request(server, path, headers=zipped)[0] == 200
    assert builds == []


def _finished_within(seconds, *args, **kwargs):
    """request(*args) on a thread: (thread, answer, did it finish within `seconds`)."""
    thread, answer = _in_background(*args, **kwargs)
    thread.join(seconds)
    return thread, answer, not thread.is_alive()


def test_a_newer_page_read_never_waits_for_an_older_card_walk(server, monkeypatch):
    """The card marks' walk runs outside their lock: a page read of a newer state finishes while an older read's
    walk is stopped (review 2, marks-wait)."""
    entered, release = _gate(monkeypatch, server.RequestHandlerClass, "_take_store_cards",
                             lambda self: self.headers.get("X-Test-Gate"))
    older, _ = _in_background(server, "/comments.json?view=page", headers={"X-Test-Gate": "1"})
    try:
        assert entered.wait(5)
        _reply(server, "card", "From the agent")
        newer, answer, finished = _finished_within(1, server, "/comments.json?view=page")
    finally:
        release.set()
        older.join(20)
    newer.join(20)
    assert finished
    status, body = answer["answer"]
    assert status == 200 and [r["text"] for r in json.loads(body)["anchors"]["s:test"][0]["replies"]] == ["From the agent"]


def test_a_newer_meta_read_never_waits_for_an_older_meta_build(server, monkeypatch):
    """Each metadata build has its own lock, named by the bytes it read: a read of newer metadata finishes while
    an older read's gzip is stopped (review 2, meta-wait)."""
    handler = server.RequestHandlerClass
    gated, entered, release = threading.local(), threading.Event(), threading.Event()
    represent, compress = handler._v2_meta_representation, sync_server.gzip.compress

    def representation(self, *args):
        gated.on = bool(self.headers.get("X-Test-Gate"))
        try:
            return represent(self, *args)
        finally:
            gated.on = False

    def slow(*args, **kwargs):
        if getattr(gated, "on", False):
            entered.set()
            assert release.wait(10)
        return compress(*args, **kwargs)

    monkeypatch.setattr(handler, "_v2_meta_representation", representation)
    monkeypatch.setattr(sync_server.gzip, "compress", slow)
    zipped = {"Accept-Encoding": "gzip"}
    older, _ = _in_background(server, "/current.meta.json", headers={**zipped, "X-Test-Gate": "1"})
    try:
        assert entered.wait(5)
        store.update_meta(handler.artifact_dir, lambda meta: meta.update(scratch="After"))
        newer, answer, finished = _finished_within(1, server, "/current.meta.json", headers=zipped)
    finally:
        release.set()
        older.join(20)
    newer.join(20)
    assert finished and answer["answer"][0] == 200
    assert json.loads(request(server, "/current.meta.json")[1])["scratch"] == "After"


def test_an_older_build_never_moves_the_response_cache_back(server, monkeypatch):
    """A build of an older state that publishes after a newer one leaves the newer entries: the cache's sequence
    never falls behind the card marks' (review 2, cache-order)."""
    handler = server.RequestHandlerClass
    local, entered, release = threading.local(), threading.Event(), threading.Event()

    class Gate(dict):  # stops the older build where it reads the cache's sequence to publish
        def get(self, key, default=None):
            value = super().get(key, default)
            if key == "seq" and getattr(local, "older", False) and not entered.is_set():
                entered.set()
                assert release.wait(10)
            return value

    built = handler._store_built

    def marked(self, *args, **kwargs):
        local.older = bool(self.headers.get("X-Test-Gate"))
        return built(self, *args, **kwargs)

    monkeypatch.setattr(handler, "_store_responses", Gate())
    monkeypatch.setattr(handler, "_store_built", marked)
    assert request(server, "/comments.json?view=page")[0] == 200
    _reply(server, "card", "first")
    older, answer = _in_background(server, "/comments.json?view=page", headers={"X-Test-Gate": "1"})
    newer = threading.Thread(target=lambda: (_reply(server, "other", "second"), request(server, "/comments.json?view=page")))
    try:
        assert entered.wait(5)
        newer.start()
        newer.join(1)
    finally:
        release.set()
        older.join(20)
    newer.join(20)
    assert answer["answer"][0] == 200
    assert handler._store_responses["seq"] == handler._store_revision[4]


def test_an_agent_write_takes_over_the_snapshot_when_no_read_holds_it(server, monkeypatch):
    """As on main, a write with no store or categories read in flight edits the read snapshot itself: no second
    parse of comments.json (review 2: FLD 15 ms per agent write)."""
    handler = server.RequestHandlerClass
    assert request(server, "/comments.json?view=page")[0] == 200
    assert request(server, "/api/categories")[0] == 200
    parses, read_hot = [], handler._read_hot
    monkeypatch.setattr(handler, "_read_hot", lambda self, *args: parses.append(1) or read_hot(self, *args))
    _reply(server, "card", "From the agent")
    assert parses == []
    page = json.loads(request(server, "/comments.json?view=page")[1])
    assert [r["text"] for r in page["anchors"]["s:test"][0]["replies"]] == ["From the agent"]


# Routes that change items already in the store: (method, path, payload, as the agent).
_ITEM_WRITES = {
    "agent reply": ("POST", "/api/comments/card/reply", {"text": "From the agent"}, True),
    "reviewer reply": ("POST", "/api/comments/card/reply", {"text": "Another note"}, False),
    "decision": ("POST", "/api/comments/ask/decision", {"verdict": "accept"}, False),
    "edit": ("PUT", "/api/comments/card", {"text": "Edited"}, True),
    "resolve": ("PUT", "/api/comments/card", {"status": "addressed_by_agent"}, True),
    "set aside": ("POST", "/api/comments/ask/answer-later", {"on": True}, False),
    "archive": ("POST", "/api/comments/card/archive", {}, False),
    "accept": ("POST", "/api/comments/card/accept", {}, False),
    "restore": ("POST", "/api/comments/gone/restore", {}, False),
    "delete": ("DELETE", "/api/comments/other", None, True),
    "send": ("POST", "/api/rounds/submit", {}, False),
    "push one": ("POST", "/api/comments/card/push", {}, False),
    "discard": ("POST", "/api/rounds/discard", {}, False),
    "plan topics": ("POST", "/api/plan-topics", {"move": "test", "topic": "Topic", "new": True}, False),
}


@pytest.mark.parametrize("route", sorted(_ITEM_WRITES))
def test_a_write_never_changes_what_a_read_in_flight_builds_from(server, monkeypatch, route):
    """With a page build and a categories build holding the read snapshot after the lock, a write that changes
    items in place parses its own store: what they hold never changes, and they answer the state they took."""
    method, path, payload, agent = _ITEM_WRITES[route]
    handler = server.RequestHandlerClass
    root = handler.artifact_dir
    ask = {"id": "ask", "anchor_id": "s:test", "version": "v1", "number": 3, "author": "agent:test", "status": "open",
           "text": "Pick", "replies": [], "decision_request": {"prompt": "Pick", "options": [{"id": "a", "label": "A"}]}}
    gone = {"id": "gone", "anchor_id": "s:gone", "version": "v1", "number": 4, "author": "agent:test",
            "status": "archived", "text": "Archived", "replies": []}
    with store.transaction(root) as tx:
        tx.comments["anchors"]["s:test"].append(ask)
        tx.comments["archived"]["s:gone"] = [gone]
    status, body = request(server, "/api/comments/card/reply", "POST", {"text": "Unsent note"})
    assert status in (200, 201), body[:200]
    if route == "discard":  # an unsent verdict for it to drop
        status, body = request(server, "/api/comments/ask/decision", "POST", {"verdict": "changes", "text": "Note",
                                                                             "defer_push": True})
        assert status in (200, 201), body[:200]
    urls =("/comments.json?view=page", "/api/categories")
    before = [request(server, url) for url in urls]
    with handler._store_responses_lock:
        handler._store_responses.clear()  # so the stopped reads below build these answers again
    monkeypatch.setattr(handler, "_categories_answers", {})
    release, changed, entered = threading.Event(), [], {url: threading.Event() for url in urls}
    base, counted = handler._store_base, handler._categories_built

    def hold(self, url, held, build):
        if not self.headers.get("X-Test-Gate"):
            return build()
        snapshot = json.dumps(held, sort_keys=True)
        entered[url].set()
        assert release.wait(10)
        out = build()
        if json.dumps(held, sort_keys=True) != snapshot:
            changed.append(url)
        return out

    def page(self, view, agent_, meta, state, hot, docs, **kwargs):
        return hold(self, urls[0], hot, lambda: base(self, view, agent_, meta, state, hot, docs, **kwargs))

    def count(self, raw, answer_key, **inputs):
        return hold(self, urls[1], [raw, inputs["store"]], lambda: counted(self, raw, answer_key, **inputs))

    monkeypatch.setattr(handler, "_store_base", page)
    monkeypatch.setattr(handler, "_categories_built", count)
    reads = [_in_background(server, url, headers={"X-Test-Gate": "1"}) for url in urls]
    try:
        assert all(event.wait(5) for event in entered.values())
        status, body = request(server, path, method, payload, AGENT if agent else None)
        assert status < 400, (status, body[:300])
    finally:
        release.set()
        for thread, _ in reads:
            thread.join(20)
    assert not changed
    assert [answer["answer"] for _, answer in reads] == before  # the state they took
    assert [request(server, url) for url in urls] != before  # the write landed
