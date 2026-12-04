"""2p1s: the first open after a restart finds the store built; slow requests leave one log line."""
import json
import os
import socket
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from test_cold_store import _cold_data, _cold_path, _page, _raw, request
from test_cold_store import sandbox as sandbox  # noqa: F401  (fixture)

from agent_annotate import cli, cold, store, sync_server


def _files(root):
    """Every file's identity under the page. page.db-shm is SQLite's shared-memory index: opening the
    database touches it, it holds no data."""
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns, p.stat().st_ino)
            for p in root.rglob("*") if p.is_file() and not p.name.endswith("-shm")}


def _start(sandbox, root, monkeypatch):
    """A server restart (cold._FILES is the process's parse cache) and its start-up warm read, done."""
    cold._FILES.clear()
    httpd, handler = sandbox(root, "proj")
    seen, original = [], handler.do_GET
    monkeypatch.setattr(handler, "do_GET", lambda self: seen.append(self.path) or original(self))
    stop = threading.Event()
    warm = threading.Thread(target=sync_server._warm_after_change,
                            args=(httpd.server_port, "", [root / "comments.json"], .05, stop), kwargs={"start": True})
    warm.start()
    deadline = time.monotonic() + 10
    while len(seen) < len(sync_server._WARM_ROUTES) and time.monotonic() < deadline:
        time.sleep(.02)
    stop.set()
    warm.join(5)
    monkeypatch.setattr(handler, "do_GET", original)
    assert len(seen) == len(sync_server._WARM_ROUTES)
    return httpd, handler


def _split_page(tmp_path, sandbox, backend="json"):
    root = _page(tmp_path / "p")
    if backend == "sqlite":
        store.import_page(root, project="p", slug="page")
        with sqlite3.connect(root / store.DB_NAME) as db:  # the bus page.db follows exists, as on a live page
            bus = Path(db.execute("SELECT value FROM meta WHERE key='bus_file'").fetchone()[0])
        bus.parent.mkdir(parents=True, exist_ok=True)
        bus.touch()
    httpd, _ = sandbox(root, "proj")
    for path in ("/comments.json?view=page", "/api/categories"):  # splits the page and saves its open record
        assert request(httpd, path)[0] == 200
    return root, httpd, root / ".cold" / f"{_raw(root)[cold.KEY]['gen']}.open"


@pytest.mark.parametrize("backend", ["json", "sqlite"])
def test_the_first_open_after_a_release_restart_writes_nothing_and_parses_nothing(tmp_path, sandbox, monkeypatch, backend):
    root, before_restart, saved = _split_page(tmp_path, sandbox, backend)
    tab = json.loads(request(before_restart, "/comments.json?view=page")[2])
    record = json.loads(saved.read_bytes())
    record.pop("check")
    cold._write_record(root, _raw(root)[cold.KEY]["gen"], {**record, "version": "0.0.1"})  # an older release's

    httpd, handler = _start(sandbox, root, monkeypatch)
    assert handler._page_marks == {}  # the start-up read registered no tab's mark
    files = _files(root)
    monkeypatch.setattr(cold, "_parse", lambda *a: pytest.fail("the first open parsed the archive"))
    monkeypatch.setattr(cold, "_write_record", lambda *a: pytest.fail("the first open wrote the open record"))
    status, _, body = request(httpd, "/comments.json?view=page")
    assert status == 200 and _files(root) == files  # no write: page.db, comments.json, .cold/ all as they were
    page = json.loads(body)
    assert page == tab and page["store_mark"] in handler._page_marks  # the served page registers its mark


def test_a_tab_open_before_the_restart_still_gets_the_whole_store_after_a_change(tmp_path, sandbox, monkeypatch):
    root, before_restart, _ = _split_page(tmp_path, sandbox)
    mark = json.loads(request(before_restart, "/comments.json?view=page")[2])["store_mark"]
    httpd, _ = _start(sandbox, root, monkeypatch)  # builds the same store, so the same mark
    assert request(httpd, "/api/comments", "POST", {"anchor_id": "d:now", "text": "Agent note", "version": "v3"},
                   {"X-Annotate-Agent": "agent:test"})[0] == 201
    poll = json.loads(request(httpd, "/comments.json?view=page", headers={"X-Annotate-Store-Mark": mark})[2])
    assert poll.get("snapshot_expired") is True and "changed_after" not in poll


def test_a_changed_archive_is_rebuilt_at_start_never_served_from_its_record(tmp_path, sandbox, monkeypatch):
    root, _, saved = _split_page(tmp_path, sandbox)
    old = json.loads(saved.read_bytes())
    archive = _cold_path(root)
    body = _cold_data(root)
    body["anchors"]["d:settled"][0].update(number=1001, text="Restored feedback")
    data = json.dumps(body).encode()
    (root / "restored").write_bytes(data)
    os.replace(root / "restored", archive)  # a restore: same name, other content and inode
    hot = _raw(root)
    hot[cold.KEY]["digest"] = cold._digest(data)
    (root / "comments.json").write_text(json.dumps(hot))

    parsed, real = [], cold._parse
    monkeypatch.setattr(cold, "_parse", lambda *a: parsed.append(a[1]) or real(*a))
    httpd, _ = _start(sandbox, root, monkeypatch)
    assert parsed  # the stale record was not trusted: the archive was read again, at start
    new = json.loads(saved.read_bytes())
    assert new["digest"] == cold._digest(data) != old["digest"] and new["stat"] != old["stat"]
    page = json.loads(request(httpd, "/comments.json?view=page")[2])
    assert page["number_max"] == 1001
    assert b"Restored feedback" in request(httpd, "/comments.json")[2]


# ── Slow-request log ──

def test_a_slow_request_logs_its_route_view_wait_status_and_size_only(tmp_path, sandbox, monkeypatch, capsys):
    root = _page(tmp_path / "p")
    httpd, _ = sandbox(root, "proj")
    request(httpd, "/comments.json?view=page")
    monkeypatch.setattr(sync_server.AnnotateHandler, "_slow_logged", 0)
    monkeypatch.setattr(sync_server, "SLOW_REQUEST_SECONDS", .2)
    capsys.readouterr()
    assert request(httpd, "/api/capabilities")[0] == 200
    assert "slow" not in capsys.readouterr().out  # fast: no line

    def hold():
        with store.transaction(root, write=False):
            time.sleep(.4)
    holder = threading.Thread(target=hold)
    holder.start()
    time.sleep(.05)
    status, headers, _ = request(httpd, "/comments.json?view=page&author=secret%40example.test",
                                 headers={"X-Annotate-Agent": "agent:secret"})
    holder.join()
    request(httpd, "/api/comments", "POST", {"anchor_id": "s:x", "text": "private words"})
    out = [line for line in capsys.readouterr().out.splitlines() if " slow " in f" {line.strip()} "]
    assert len(out) == 1, out  # the POST took no time
    line = out[0]
    assert " GET /comments.json view=page " in line and f"status {status} {headers['Content-Length']}B" in line
    wall, waited = (float(line.split(word)[1].split("s ")[0]) for word in (" view=page ", " lock "))
    assert .3 <= waited <= wall
    assert "secret" not in line and "author" not in line


def test_slow_lines_stop_at_the_per_process_cap(tmp_path, sandbox, monkeypatch, capsys):
    httpd, _ = sandbox(_page(tmp_path / "p"), "proj")
    monkeypatch.setattr(sync_server.AnnotateHandler, "_slow_logged", 0)
    monkeypatch.setattr(sync_server, "SLOW_REQUEST_SECONDS", 0)
    monkeypatch.setattr(sync_server, "SLOW_REQUEST_LINES", 3)
    capsys.readouterr()
    with socket.create_connection(httpd.server_address, timeout=5) as raw:  # a malformed request line
        raw.sendall(b"NONSENSE\r\n\r\n")
        assert b"Bad request" in raw.recv(4096)
    for _ in range(4):
        request(httpd, "/api/capabilities")
    out = [line for line in capsys.readouterr().out.splitlines() if line.strip().startswith("slow ")]
    assert len(out) == 3 and "status 400" in out[0] and "last slow line" in out[2]


def test_a_server_log_past_its_size_moves_aside_at_the_next_start(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "SERVER_LOG_BYTES", 10)
    with cli._server_log("page") as log:
        log.write(b"0123456789")  # at the size: kept
    with cli._server_log("page") as log:
        log.write(b"more")
    assert (tmp_path / "page.log").read_bytes() == b"0123456789more" and not (tmp_path / "page.log.1").exists()
    with cli._server_log("page") as log:  # past it: moved aside, a new log begins
        log.write(b"new")
    assert (tmp_path / "page.log.1").read_bytes() == b"0123456789more"
    assert (tmp_path / "page.log").read_bytes() == b"new"
