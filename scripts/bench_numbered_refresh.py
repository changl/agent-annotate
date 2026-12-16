"""#294. Synthetic single-writer experiment only. Run python3 -B scripts/bench_numbered_refresh.py [--bench].

The only tracked mutations here are on already published, explicitly numbered
cards in the hot part of a JSON store. No writer discovery, live paths, sends or browser.
"""
import gzip
import json
import secrets
import sys
import threading
from collections import deque
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from statistics import median
from time import perf_counter, process_time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]
import conftest  # noqa: E402,F401  sandbox before annotate imports
import scratch  # noqa: E402
from store_stress import ANCHOR, make_page  # noqa: E402
from test_fast_writes import request  # noqa: E402

from agent_annotate import cold, store, sync_server  # noqa: E402

PAGE = "/comments.json?view=page"
FULL = "/comments.json?view=poll"
CURSOR = "X-Experiment-Since"
MARK = "X-Annotate-Store-Mark"
OTHER = "s:other"


class Changes:
    """One epoch per page/server. Record only touched buckets, including removals."""

    def __init__(self, page):
        self.page = page
        self.log = deque(maxlen=16)
        self.reset()

    def stamp(self):
        return (sync_server._file_stat(self.page / "comments.json"),
                sync_server._file_stat(self.page / "current.meta.json"), cold.stamp(self.page))

    def reset(self):
        self.log.clear()
        self.epoch = secrets.token_hex(8)
        self.number = 0
        self.stored = self.stamp()

    def current(self):
        if self.stored != self.stamp():  # a write we didn't record
            self.reset()
        return f"{self.epoch}:{self.number}"

    def record(self, before, data, anchor):
        self.number += 1
        event = [self.number, anchor, data["anchors"].get(anchor), data["archived"].get(anchor)]
        self.log.append((before, json.dumps(event, separators=(",", ":")).encode()))
        self.stored = self.stamp()

    def since(self, cursor):
        for i, (before, _) in enumerate(self.log):
            if before == cursor:
                return b"[" + b",".join(body for _, body in list(self.log)[i:]) + b"]"
        return None


def experiment(base, changes):
    class Numbered(base):
        def _v2_get_store(self, parsed):
            since = self.headers.get(CURSOR)
            if since is None or parsed.query != "view=poll" or self._agent_reader():
                return super()._v2_get_store(parsed)
            with store.transaction(self.artifact_dir, write=False):
                current = changes.current()
                if self._capture is not None:  # /api/poll needs no full serialization
                    self._capture.append(current)
                    return
                self.next_cursor = current
                if not self.headers.get(MARK):
                    if since == current:
                        return self._respond(204, b"", cache_control="no-store")
                    body = changes.since(since)
                    if body:
                        return self._respond(226, body, cache_control="no-store")
                return super()._v2_get_store(parsed)

        def end_headers(self):
            if getattr(self, "next_cursor", None):
                self.send_header(CURSOR, self.next_cursor)
                self.next_cursor = None
            super().end_headers()

    return Numbered


@contextmanager
def serving(page, changes):
    base = sync_server.make_handler(page, slug="page", bus_dir=page.parent / "bus",
                                    local_author="reviewer@example.test")
    handler = experiment(base, changes) if changes else base
    with sync_server.ReviewHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(.01,))
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def fixture(root, size):
    page = make_page(root, 20)
    with store.transaction(page):
        data = store.read_json_strict(page / "comments.json")
        card = data["anchors"][ANCHOR][0]
        data["anchors"][OTHER] = [dict(card, anchor_id=OTHER, id="other", number=2)]
        for i in range(size):
            aid = f"s:old{i}"
            area = "archived" if i % 2 else "anchors"
            data[area][aid] = [dict(card, id=f"old{i}", number=i+3, anchor_id=aid,
                                    status="archived" if i % 2 else "addressed_by_agent",
                                    text=f"Review {i}. " * 30)]
        store.write_json(page / "comments.json", data)
        history = [{"version": f"v{i}", "ts": f"2026-09-{i:02}T10:00:00Z"} for i in range(1, 21)]
        store.write_json(page / "current.meta.json", {"current": "v20", "history": history})
        for item in history:
            store.append_round(page, dict(item, id=item["version"], answers=[{"text": "Saved"}]))
    return page


def change(page, changes, anchor=OTHER, action="reply"):
    with store.transaction(page):
        before = changes.current() if changes else None
        data = store.read_json_strict(page / "comments.json")
        if action == "reply":
            replies = data["anchors"][anchor][0]["replies"]
            replies.append({"author": "agent:test", "text": f"Saved {len(replies)}"})
        elif action == "archive":
            items = data["anchors"].pop(anchor)
            items[0]["status"] = "archived"
            data["archived"][anchor] = items
        else:
            assert action == "delete"
            del data["archived"][anchor]
        store.write_json(page / "comments.json", data)
        if changes:
            changes.record(before, data, anchor)


class Tab:
    def __init__(self, server, numbered):
        self.server = server
        self.cursor = "start" if numbered else None
        self.wire = 0

    def get(self, path, headers=None):
        status, response, body = request(self.server, path, headers={"Accept-Encoding": "gzip", **(headers or {})})
        self.wire += len(body)
        assert status in (200, 204, 226, 304), (path, status, body[:200])
        if body and response.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return status, response, json.loads(body) if body else None

    def refresh(self, mark=None):
        headers = {CURSOR: self.cursor} if self.cursor else {}
        status, response, data = self.get(FULL, {**headers, **({MARK: mark} if mark else {})})
        if status == 200:
            # The partial-to-full transition consumes these hints once.
            data.pop("changed_after", None)
            data.pop("snapshot_expired", None)
            self.clean = data
            self.etag = response["ETag"]
        elif status == 226:
            epoch, number = self.cursor.split(":")
            for expected, (n, anchor, active, archived) in enumerate(data, int(number)+1):
                assert n == expected
                for key, items in (("anchors", active), ("archived", archived)):
                    if items is None:
                        self.clean[key].pop(anchor, None)
                    else:
                        self.clean[key][anchor] = items
            assert response[CURSOR] == f"{epoch}:{data[-1][0]}"
        else:
            assert status == 204 and response[CURSOR] == self.cursor
        self.cursor = response.get(CURSOR)
        return status

    def show(self, editing=None):
        if not self.cursor:
            return self.clean
        # Freeze membership while polls continue. Only the bucket being edited is mutable.
        shown = {**self.clean, **{key: self.clean[key].copy() for key in ("anchors", "archived")}}
        if editing:
            shown["anchors"][editing] = deepcopy(shown["anchors"][editing])
        return shown


def check(page):
    changes = Changes(page)
    with serving(page, changes) as server:
        tab = Tab(server, True)

        def verify(status):
            assert tab.refresh() == status
            assert tab.clean == tab.get(FULL)[2]

        verify(200)
        verify(204)
        for n in range(1, 21):
            change(page, changes, ANCHOR if n == 1 else OTHER)
            verify(226)
            if n == 7:
                shown = tab.show(ANCHOR)
                shown["anchors"][ANCHOR][0]["replies"].append({"pending": True, "text": "draft"})
            if n == 8:  # simulate rejection after the unrelated poll completed
                assert len(shown["anchors"][OTHER][0]["replies"]) == 6
                draft = shown["anchors"][ANCHOR][0]["replies"].pop()["text"]
            if n >= 8:
                assert draft == "draft" and len(tab.show()["anchors"][ANCHOR][0]["replies"]) == 1
        for _ in range(16):
            change(page, changes)
        verify(226)
        change(page, changes, ANCHOR, "archive")
        verify(226)
        change(page, changes, ANCHOR, "delete")
        verify(226)
        for _ in range(17):
            change(page, changes)
        verify(200)
        for invalid in ("unknown", f"{changes.epoch}:999"):
            tab.cursor = invalid
            verify(200)
        mark = tab.get(PAGE)[2]["store_mark"]
        change(page, changes)
        assert tab.refresh(mark) == 200 and tab.clean == tab.get(FULL)[2]
        change(page, None)
        verify(200)
        change(page, changes)
        verify(226)
    with serving(page, Changes(page)) as server:
        tab.server = server
        verify(200)
        verify(204)
    print("Full-read parity passed: idle, 20 polls, rejected draft, batch, archive/delete, overflow, "
          "unknown/future, untracked write, restart")


def trial(page, numbered, previous):
    changes = Changes(page) if numbered else None
    with serving(page, changes) as server:
        tab = Tab(server, numbered)
        partial = tab.get(PAGE)[2]
        assert partial["partial"] and partial["omitted"]
        paths = ["/current.meta.json", "/api/read-state", "/api/categories", "/api/session-monitor",
                 "/api/project", "/api/delivery", "/api/board"]
        tags = {path: tab.get(path)[1]["ETag"] for path in paths}
        # The first scheduled poll may still name the partial view from before History.
        gate = "/api/poll?" + urlencode([("u", "." + path) for path in [previous, *paths]])
        metrics = {}

        @contextmanager
        def measure(name):
            start, cpu, wire = perf_counter(), process_time(), tab.wire
            yield
            metrics[name] = [(perf_counter() - start)*1000, (process_time() - cpu)*1000, tab.wire - wire]

        with measure("history"):
            assert tab.refresh(partial["store_mark"]) == 200
            history = tab.get("/api/history")[2]
            shown = tab.show()
        assert len(history["rounds"]) == len(history["versions"]) == 20
        assert sum(len(shown[key]) for key in ("anchors", "archived")) == 1502
        with measure("write"):
            change(page, changes)
        before = sync_server._file_stat(page / "comments.json")
        assert cold.stamp(page) and store.read_json_strict(page / "comments.json")[cold.KEY]["docs"] is None
        with measure("poll"):
            headers = {CURSOR: tab.cursor} if numbered else {}
            current = tab.get(gate, headers)[2]["etags"]
            assert current["." + previous] and current.get("." + FULL) != (tab.cursor or tab.etag)
            status = tab.refresh()
            for path in paths:
                if current["." + path] != tags[path]:
                    tab.get(path, {"If-None-Match": tags[path]})
        # A page projection after write_json rebalances cold data. That untracked
        # replacement must invalidate the cursor, even when the result is identical.
        replaced = before != sync_server._file_stat(page / "comments.json")
        assert replaced == (previous == PAGE)
        if replaced:
            assert store.read_json_strict(page / "comments.json")[cold.KEY]["docs"] is not None
        assert status == (226 if numbered and not replaced else 200)
        assert tab.clean == tab.get(FULL)[2]
        assert shown["anchors"][OTHER][0]["replies"] == []
        assert len(tab.clean["anchors"][OTHER][0]["replies"]) == 1
        return metrics, history, shown, tab.clean


def bench(run, source, previous):
    print("Prior poll", previous)
    rows = {False: [], True: []}
    for i in range(6):
        pair = []
        for numbered in ((True, False) if i % 2 else (False, True)):
            view = previous.split("=")[1]
            page = run.copytree(source, f"{view}-{i}-{numbered}/page")
            metrics, *result = trial(page, numbered, previous)
            pair.append(result)
            rows[numbered].append(metrics)
            print(i, "numbered" if numbered else "full", json.dumps(metrics))
        assert pair[0] == pair[1]
    for numbered, trials in rows.items():
        for name in trials[0]:
            print("numbered" if numbered else "full", name, "median ms / CPU ms / encoded body bytes",
                  *(round(median(col), 2) for col in zip(*(row[name] for row in trials))))


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--bench"]):
        sys.exit(__doc__)
    run = scratch.lease_for_process("numbered-refresh", cap=128 << 20)
    check(fixture(run.path / "check", 8))
    if "--bench" in sys.argv:
        source = fixture(run.path / "source", 1500)
        for previous in (PAGE, FULL):
            bench(run, source, previous)
