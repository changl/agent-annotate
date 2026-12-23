"""2p1s: the first open after a restart finds the archive parsed; slow requests leave one log line."""
import errno
import json
import os
import socket
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest
from test_cold_store import _cold_data, _cold_path, _page, _raw, request
from test_cold_store import sandbox as sandbox  # noqa: F401  (fixture)

from agent_annotate import cli, cold, deployment, review_versions, store, sync_server


def _files(root):
    """Every file's identity under the page. page.db-shm is SQLite's shared-memory index: opening the
    database touches it, it holds no data."""
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns, p.stat().st_ino)
            for p in root.rglob("*") if p.is_file() and not p.name.endswith("-shm")}


def _start(sandbox, root):
    """A server restart (cold._FILES is the process's parse cache) and its start-up parse, done."""
    cold._FILES.clear()
    httpd, handler = sandbox(root, "proj")
    sync_server._warm_start(root, 0)
    return httpd, handler


def _split_page(tmp_path, sandbox, backend="json"):
    root = _page(tmp_path / "p")
    (root / "current.html").symlink_to("versions/v3.html")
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


def _older_release(root, saved):
    """The open record as an older release left it: this one parses the archive again."""
    record = json.loads(saved.read_bytes())
    record.pop("check")
    cold._write_record(root, _raw(root)[cold.KEY]["gen"], {**record, "version": "0.0.1"})


# ── Start-up parse ──

@pytest.mark.parametrize("backend", ["json", "sqlite"])
def test_the_start_up_parse_writes_nothing_and_the_first_open_parses_nothing(tmp_path, sandbox, monkeypatch, backend):
    root, before_restart, saved = _split_page(tmp_path, sandbox, backend)
    tab = json.loads(request(before_restart, "/comments.json?view=page")[2])
    _older_release(root, saved)
    files = _files(root)

    httpd, handler = _start(sandbox, root)
    assert _files(root) == files  # the start-up parse wrote nothing: page.db, comments.json, .cold/ as they were
    assert handler._page_marks == {}  # and read no page view: tabs from before the restart keep expired marks
    monkeypatch.setattr(cold, "_parse", lambda *a: pytest.fail("the first open parsed the archive"))
    status, _, body = request(httpd, "/comments.json?view=page")
    assert status == 200 and json.loads(body) == tab
    record = json.loads(saved.read_bytes())  # the first open saved this release's record, as it does without a start-up parse
    assert record["version"] != "0.0.1"


def test_an_open_during_the_start_up_parse_waits_for_it_and_parses_nothing(tmp_path, sandbox, monkeypatch):
    root, before_restart, saved = _split_page(tmp_path, sandbox)
    tab = json.loads(request(before_restart, "/comments.json?view=page")[2])
    _older_release(root, saved)
    cold._FILES.clear()
    httpd, _ = sandbox(root, "proj")
    parsing, release, real, parses = threading.Event(), threading.Event(), cold._parse, []

    def held(*args):
        parses.append(threading.current_thread().name)
        if threading.current_thread().name == "start-up":
            parsing.set()
            assert release.wait(10)
        return real(*args)
    monkeypatch.setattr(cold, "_parse", held)
    monkeypatch.setattr(cold, "PARSE_WAIT", 10)  # a parse that finishes within the wait (the next test: one that stalls)
    warm = threading.Thread(name="start-up", target=sync_server._warm_start, args=(root, 0))
    warm.start()
    opened = []
    try:
        assert parsing.wait(5)
        started = time.monotonic()
        assert request(httpd, "/")[0] == 200  # the page's HTML needs no archive: answered while the parse is held
        assert time.monotonic() - started < 2 and warm.is_alive()
        viewer = threading.Thread(target=lambda: opened.extend(request(httpd, path) for path in (
            "/content", "/comments.json?view=page")))  # the open's archive readers
        viewer.start()
        viewer.join(.5)
        assert viewer.is_alive() and parses == ["start-up"]  # the open waits for the parse under way
    finally:
        release.set()
        warm.join(5)
    viewer.join(10)
    assert opened[0][0] == opened[1][0] == 200 and json.loads(opened[1][2]) == tab
    assert parses == ["start-up"]  # one parse for both
    key = (str(root), _raw(root)[cold.KEY]["gen"])
    assert cold._FILES[key][2].record is not None  # the open saved this release's record from the shared parse
    assert json.loads(saved.read_bytes())["version"] != "0.0.1"


def test_an_open_waits_for_a_stalled_start_up_parse_half_a_second_then_reads_alone(tmp_path, sandbox, monkeypatch):
    """A start-up parse that stalls (a review held one and the open took 4.7 s) holds the open PARSE_WAIT at most."""
    root, before_restart, saved = _split_page(tmp_path, sandbox)
    tab = json.loads(request(before_restart, "/comments.json?view=page")[2])
    _older_release(root, saved)
    cold._FILES.clear()
    httpd, _ = sandbox(root, "proj")
    started = time.monotonic()
    assert request(httpd, "/comments.json?view=page")[0] == 200
    own = time.monotonic() - started  # the open's own read, with no start-up parse
    _older_release(root, saved)
    cold._FILES.clear()
    httpd, _ = sandbox(root, "proj")  # restarted again: no store cached in the handler
    parsing, release, real, parses = threading.Event(), threading.Event(), cold._parse, []

    def held(*args):
        parses.append(threading.current_thread().name)
        if threading.current_thread().name == "start-up":
            parsing.set()
            assert release.wait(10)
        return real(*args)
    monkeypatch.setattr(cold, "_parse", held)
    warm = threading.Thread(name="start-up", target=sync_server._warm_start, args=(root, 0))
    warm.start()
    try:
        assert parsing.wait(5)
        started = time.monotonic()
        status, _, body = request(httpd, "/comments.json?view=page")
        took = time.monotonic() - started
    finally:
        release.set()
        warm.join(5)
    assert status == 200 and json.loads(body) == tab
    assert len(parses) == 2  # the open parsed on its own beside the held one
    assert .5 <= took < .5 + own + 1, f"open took {took:.2f} s (own read {own:.2f} s)"


def test_a_failed_start_up_parse_leaves_the_open_to_read_as_ever(tmp_path, sandbox, monkeypatch, capsys):
    root, before_restart, saved = _split_page(tmp_path, sandbox)
    tab = json.loads(request(before_restart, "/comments.json?view=page")[2])
    _older_release(root, saved)
    errors, real = [], cold._parse

    def broken(*args):
        if threading.current_thread().name == "start-up":
            raise RuntimeError("scratch")
        return real(*args)
    monkeypatch.setattr(threading, "excepthook", lambda event: errors.append(event.exc_value))
    monkeypatch.setattr(cold, "_parse", broken)
    cold._FILES.clear()
    warm = threading.Thread(name="start-up", target=sync_server._warm_start, args=(root, 0))
    warm.start()
    warm.join(5)
    assert not errors and "start-up parse skipped: RuntimeError" in capsys.readouterr().out
    httpd, _ = sandbox(root, "proj")
    status, _, body = request(httpd, "/comments.json?view=page")
    assert status == 200 and json.loads(body) == tab


def test_the_start_up_parse_reads_only_the_store_s_own_summary(tmp_path, sandbox, monkeypatch):
    root, before_restart, saved = _split_page(tmp_path, sandbox)
    tab = json.loads(request(before_restart, "/comments.json?view=page")[2])
    _older_release(root, saved)
    gen, parsed, real = _raw(root)[cold.KEY]["gen"], [], cold._parse
    monkeypatch.setattr(cold, "_parse", lambda *a: parsed.append(threading.current_thread().name) or real(*a))
    hot = _raw(root)
    item = next(items[0] for items in hot["anchors"].values() if items)
    item["text"] = f'quoted: "cold": {{"gen": {gen + 1}, "digest": "x"}}'  # in a string: escaped, no key
    (root / "comments.json").write_text(json.dumps(hot))
    cold._FILES.clear()
    warm = threading.Thread(name="start-up", target=sync_server._warm_start, args=(root, 0))
    warm.start()
    warm.join(5)
    assert parsed == ["start-up"]
    item["cold"] = {"gen": gen, "digest": hot[cold.KEY]["digest"]}  # a nested key too: the reader decides alone
    (root / "comments.json").write_text(json.dumps(hot))
    parsed.clear()
    cold._FILES.clear()
    sync_server._warm_start(root, 0)
    assert parsed == []
    httpd, _ = sandbox(root, "proj")
    status, _, body = request(httpd, "/comments.json?view=page")
    assert status == 200 and json.loads(body)["number_max"] == tab["number_max"] and len(parsed) == 1


def test_the_start_up_parse_reads_the_generation_the_store_names(tmp_path, sandbox, monkeypatch):
    root, _, saved = _split_page(tmp_path, sandbox)
    _older_release(root, saved)
    gen = _raw(root)[cold.KEY]["gen"]
    _cold_path(root, gen + 1).write_text('{"anchors": {"d:scratch": [null]}}')  # unreferenced and malformed
    errors, parsed, real = [], [], cold._parse
    monkeypatch.setattr(threading, "excepthook", lambda event: errors.append(event.exc_value))
    monkeypatch.setattr(cold, "_parse", lambda *a: parsed.append(a[1]) or real(*a))
    cold._FILES.clear()
    worker = threading.Thread(target=sync_server._warm_start, args=(root, 0))
    worker.start()
    worker.join(5)
    assert not errors and parsed == [gen]
    httpd, _ = sandbox(root, "proj")
    assert request(httpd, "/comments.json?view=page")[0] == 200 and parsed == [gen]


def test_the_start_up_parse_lets_requests_go_first(monkeypatch):
    ran = []
    monkeypatch.setattr(cold, "preload", lambda root, idle: ran.append(time.perf_counter()))
    monkeypatch.setattr(sync_server.AnnotateHandler, "_last_request", time.perf_counter())
    began = sync_server.AnnotateHandler._last_request
    sync_server._warm_start(Path("unused"), .3)
    assert ran and ran[0] - began >= .3


def test_a_tab_open_before_the_restart_still_gets_the_whole_store_after_a_change(tmp_path, sandbox):
    root, before_restart, _ = _split_page(tmp_path, sandbox)
    mark = json.loads(request(before_restart, "/comments.json?view=page")[2])["store_mark"]
    httpd, _ = _start(sandbox, root)
    assert request(httpd, "/api/comments", "POST", {"anchor_id": "d:now", "text": "Agent note", "version": "v3"},
                   {"X-Annotate-Agent": "agent:test"})[0] == 201
    poll = json.loads(request(httpd, "/comments.json?view=page", headers={"X-Annotate-Store-Mark": mark})[2])
    assert poll.get("snapshot_expired") is True and "changed_after" not in poll


def test_a_changed_archive_is_parsed_again_never_served_from_its_record(tmp_path, sandbox, monkeypatch):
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
    httpd, _ = _start(sandbox, root)
    assert parsed and json.loads(saved.read_bytes()) == old  # the stale record was not trusted, nor rewritten at start
    page = json.loads(request(httpd, "/comments.json?view=page")[2])
    assert page["number_max"] == 1001 and len(parsed) == 1
    new = json.loads(saved.read_bytes())
    assert new["digest"] == cold._digest(data) != old["digest"] and new["stat"] != old["stat"]
    assert b"Restored feedback" in request(httpd, "/comments.json")[2]


# ── Slow-request log ──

def _slow_lines(capsys):
    return [line for line in capsys.readouterr().out.splitlines() if line.strip().startswith("slow ")]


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
    out = _slow_lines(capsys)
    assert len(out) == 1, out  # the POST took no time
    line = out[0]
    assert " GET /comments.json view=page " in line and f"status {status} {headers['Content-Length']}B" in line
    wall, waited = (float(line.split(word)[1].split("s ")[0]) for word in (" view=page ", " lock "))
    assert .3 <= waited <= wall
    assert "secret" not in line and "author" not in line


def test_a_slow_line_names_a_fixed_route_never_a_value_from_the_path(tmp_path, sandbox, monkeypatch, capsys):
    root = _page(tmp_path / "p")
    (root / "versions" / "v4.html").write_text('<p data-anchor-id="d:draft">Draft</p>')
    token = review_versions.stage(root, "v4", "draft", None, {})["preview"]
    httpd, _ = sandbox(root, "proj")
    monkeypatch.setattr(sync_server.AnnotateHandler, "_slow_logged", 0)
    monkeypatch.setattr(sync_server, "SLOW_REQUEST_SECONDS", 0)
    capsys.readouterr()
    assert request(httpd, f"/__review_preview/v4/{token}?q=private-value")[0] == 200
    request(httpd, "/api/plans/private-plan")
    request(httpd, "/api/comments/private-id/reply", "POST", {"text": "private words"})
    request(httpd, "/private-file-name.txt")
    out = "\n".join(_slow_lines(capsys))
    assert token not in out and "private" not in out
    for label in ("GET /__review_preview/* ", "GET /api/plans/* ", "POST /api/comments/*/reply ", "GET other "):
        assert label in out, out


def test_a_handler_that_fails_after_the_headers_is_never_logged_as_a_stalled_body(tmp_path, sandbox, monkeypatch, capsys):
    # em5q repair 2, F10: the line says what is known, not "stalled in the body".
    httpd, _ = sandbox(_page(tmp_path / "p"), "proj")
    monkeypatch.setattr(sync_server.AnnotateHandler, "_slow_logged", 0)
    monkeypatch.setattr(sync_server, "SLOW_REQUEST_SECONDS", 0)

    def fails(self, *args):
        raise RuntimeError("handler failed after reading the request")
    monkeypatch.setattr(sync_server.AnnotateHandler, "_v2_post_comments", fails)
    capsys.readouterr()
    with pytest.raises(Exception):
        request(httpd, "/api/comments", "POST", {"anchor_id": "s:x", "text": "words"})
    line = next(line for line in _slow_lines(capsys) if "POST /api/comments " in line)
    assert "(no answer, after the headers)" in line and "body" not in line, line


def test_a_request_the_parser_rejects_still_logs_and_never_raises(tmp_path, sandbox, monkeypatch, capsys):
    httpd, _ = sandbox(_page(tmp_path / "p"), "proj")
    monkeypatch.setattr(sync_server.AnnotateHandler, "_slow_logged", 0)
    monkeypatch.setattr(sync_server, "SLOW_REQUEST_SECONDS", 0)
    capsys.readouterr()
    with socket.create_connection(httpd.server_address, timeout=5) as raw:  # an unsupported method, bad target
        raw.sendall(b"PATCH http://[private HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        assert b" 501 " in raw.recv(4096)
    with socket.create_connection(httpd.server_address, timeout=5) as raw:  # a method that is any text
        raw.sendall(b"PRIVATE-WORDS /api/capabilities HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        assert b" 501 " in raw.recv(4096)
    assert request(httpd, "/api/capabilities")[0] == 200
    captured = capsys.readouterr()
    assert "PATCH other " in captured.out and "other /api/capabilities " in captured.out
    assert "private" not in captured.out.lower()
    assert "Traceback" not in captured.err and "ValueError" not in captured.err


@pytest.mark.parametrize("fails", ["write", "flush"])
def test_a_slow_line_the_log_cannot_take_never_reaches_the_handler(tmp_path, sandbox, monkeypatch, fails):
    httpd, _ = sandbox(_page(tmp_path / "p"), "proj")
    errors, real = [], sys.stdout

    class FullLog:  # the disk is full for slow lines only
        def write(self, line):
            if fails == "write" and line.startswith("  slow "):
                raise OSError(errno.ENOSPC, "scratch log is full")
            self.pending = line.startswith("  slow ")
            return real.write(line)

        def flush(self):
            if fails == "flush" and getattr(self, "pending", False):
                raise OSError(errno.ENOSPC, "scratch log is full")
            real.flush()
    monkeypatch.setattr(httpd, "handle_error", lambda *a: errors.append(sys.exc_info()[1]))
    monkeypatch.setattr(sync_server.AnnotateHandler, "_slow_logged", 0)
    monkeypatch.setattr(sync_server, "SLOW_REQUEST_SECONDS", 0)
    monkeypatch.setattr(sys, "stdout", FullLog())
    assert request(httpd, "/api/capabilities")[0] == 200
    assert request(httpd, "/api/capabilities")[0] == 200  # the server still answers
    time.sleep(.25)  # handle_error runs after the response, when the handler returns
    assert not errors, errors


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
    out = _slow_lines(capsys)
    assert len(out) == 3 and "status 400" in out[0] and "last slow line" in out[2]


def test_a_server_start_never_moves_the_page_log(tmp_path, monkeypatch):
    """Slow lines are capped per process; the log is only ever appended to, never moved under a running server."""
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    log = tmp_path / "page.log"
    log.write_bytes(b"an earlier server's output\n" + b"x" * (8 * 1024 * 1024 + 1))
    before = log.stat().st_ino
    with socket.socket() as probe:  # a free port for the spawn's check
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    pid = deployment._spawn({"slug_dir": str(tmp_path / "page"), "port": port},
                            [sys.executable, "-c", "print('the new server')"])
    os.waitpid(pid, 0)
    assert log.stat().st_ino == before and not (tmp_path / "page.log.1").exists()
    body = log.read_bytes()
    assert body.startswith(b"an earlier server's output\n") and body.endswith(b"the new server\n")
