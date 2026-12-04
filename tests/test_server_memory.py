"""3ifq: a page server's memory stays near its live objects while agent writes grow the store.

macOS malloc kept every freed multi-MB block (whole-store JSON, its gzip) resident, and a store that grows by
an item each write never fit the blocks it kept: FLD's server grew ~85 MiB per agent note."""

import json
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from agent_annotate import cli

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS malloc's cache of freed large blocks")


def _rss_mib(pid) -> float:
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout) / 1024


def test_server_memory_stays_flat_over_agent_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path / "logs")
    page, bus = tmp_path / "page", tmp_path / "bus" / "reviews"
    page.mkdir()
    bus.mkdir(parents=True)
    (page / "current.html").write_text('<h1 data-anchor-id="title">review</h1>')
    (page / "current.meta.json").write_text(json.dumps({"current": "v1", "history": [{"version": "v1"}]}))
    items = [{"id": f"c{i}", "anchor_id": "title", "text": f"{i} " + "x" * 4000, "author": "agent:seed",
              "created_at": "2026-12-01T00:00:00Z", "version": "v1", "status": "open", "replies": []} for i in range(2000)]
    (page / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"title": items}, "archived": {}}))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    pid = cli._start_server(page, port, bus, None)
    base = f"http://127.0.0.1:{port}/"

    def call(path, body=None):
        request = urllib.request.Request(base + path, data=body and json.dumps(body).encode(), headers={
            "Accept-Encoding": "gzip", "Content-Type": "application/json", "X-Annotate-Agent": "agent:memory"})
        with urllib.request.urlopen(request, timeout=60) as response:
            response.read()

    def round_trip(i):  # an agent note, then a whole-store read: each answer a little larger than the last
        call("api/comments", {"anchor_id": "title", "text": f"note {i}"})
        call("comments.json?view=poll")

    try:
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        for i in range(3):
            round_trip(i)
        before = _rss_mib(pid)
        for i in range(3, 23):
            round_trip(i)
        after = _rss_mib(pid)
    finally:
        cli._stop_server(pid)
    # Each round frees ~16 MB of answers; kept, 20 rounds hold ~300 MiB more. Without the cache: a few MiB.
    assert after - before < 60, f"server RSS grew {after - before:.0f} MiB over 20 agent writes ({before:.0f} -> {after:.0f})"
