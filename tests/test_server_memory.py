"""3ifq: a page server's memory stays near its live objects while agent writes grow the store.

macOS malloc kept every freed multi-MB block (whole-store JSON, its gzip) resident, and a store that grows by
an item each write never fit the blocks it kept: FLD's server grew ~85 MiB per agent note."""

import json
import os
import shutil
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


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.parametrize("launch,caller,marker", [("direct", None, None), ("direct", "1", None),
                                                  ("direct", "1", "1"), ("managed", None, None)])
def test_every_start_sets_the_cache_for_the_server_only(tmp_path, monkeypatch, launch, caller, marker):
    """Every start (version_guard's printed repair runs the module directly) gets the default; programs the server
    runs get the caller's environment; a caller's own value wins for both, even beside a stale or inherited marker."""
    from agent_annotate.paths import PACKAGE_DIR

    if launch == "managed" and "site-packages" in PACKAGE_DIR.parts:
        pytest.skip("an installed runtime starts its own package, not the copy")
    root = tmp_path / "checkout"  # a source checkout without a build receipt: the server runs git at import
    shutil.copytree(PACKAGE_DIR, root / "src" / "agent_annotate", ignore=shutil.ignore_patterns("_build.json"))
    (root / ".git").mkdir()
    (tmp_path / "bin").mkdir()
    seen = tmp_path / "git-saw"
    git = tmp_path / "bin" / "git"
    git.write_text(f'#!/bin/sh\necho "child=${{MallocLargeCache-unset}} ${{AGENT_ANNOTATE_MALLOC_DEFAULT-}}" > {seen}.w\n'
                   f'ps -E -o command= -p $PPID >> {seen}.w\nmv {seen}.w {seen}\necho 0123\n')
    git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.delenv("MallocLargeCache", raising=False)
    if caller:
        monkeypatch.setenv("MallocLargeCache", caller)
    if marker:
        monkeypatch.setenv("AGENT_ANNOTATE_MALLOC_DEFAULT", marker)
    else:
        monkeypatch.delenv("AGENT_ANNOTATE_MALLOC_DEFAULT", raising=False)
    if launch == "direct":
        subprocess.run([sys.executable, "-m", "agent_annotate.sync_server", "--help"], cwd=root / "src",
                       check=True, capture_output=True)
    else:
        monkeypatch.setenv("PYTHONPATH", str(root / "src"))
        monkeypatch.setattr(cli, "LOG_DIR", tmp_path / "logs")
        (tmp_path / "page").mkdir()
        pid = cli._start_server(tmp_path / "page", _free_port(), tmp_path / "bus", None)
        try:
            for _ in range(200):
                if seen.exists():
                    break
                time.sleep(0.05)
        finally:
            cli._stop_server(pid)
    child, server = seen.read_text().splitlines()
    assert child == f"child={caller or 'unset'} "
    assert f"MallocLargeCache={caller or '0'}" in server.split()


def test_a_failed_re_exec_starts_the_server_as_before(monkeypatch):
    """The re-exec can fail (its interpreter replaced mid-upgrade): the server still starts, cache on, and says so."""
    from agent_annotate.paths import PACKAGE_DIR

    monkeypatch.delenv("MallocLargeCache", raising=False)
    monkeypatch.delenv("AGENT_ANNOTATE_MALLOC_DEFAULT", raising=False)
    code = ("import os, runpy, sys\n"
            "def gone(path, *rest): raise FileNotFoundError(2, 'No such file or directory', path)\n"
            "os.execve = gone\n"
            "sys.argv = ['sync_server', '--help']\n"
            "runpy.run_module('agent_annotate.sync_server', run_name='__main__')\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=PACKAGE_DIR.parent, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "usage:" in done.stdout
    assert len([line for line in done.stderr.splitlines() if "re-exec failed" in line]) == 1, done.stderr


class _Execed(Exception):
    pass


def _no_exec(*_):
    raise _Execed


def test_a_marker_with_this_pid_never_drops_a_callers_own_value(monkeypatch):
    """A leftover marker that happens to name this pid, beside a caller's MallocLargeCache=1, keeps the 1."""
    from agent_annotate.server_malloc import use_server_allocator

    monkeypatch.setattr(os, "execve", _no_exec)
    monkeypatch.setenv("MallocLargeCache", "1")
    monkeypatch.setenv("AGENT_ANNOTATE_MALLOC_DEFAULT", str(os.getpid()))
    use_server_allocator()
    assert os.environ.get("MallocLargeCache") == "1"


def test_a_host_that_imports_store_stress_is_never_re_execed(tmp_path, monkeypatch):
    """Only running the stress tool as a script switches allocator; a Python host calling its main() keeps running."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "store_stress", Path(__file__).resolve().parents[1] / "scripts" / "store_stress.py")
    stress = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stress)
    reached = []
    monkeypatch.setattr(stress, "run", lambda *a: reached.append(a) or {
        "backend": "sqlite", "writes": 0, "lost": [], "failures": [], "differences": None, "seconds": 0.0})
    monkeypatch.setattr(os, "execve", _no_exec)
    monkeypatch.delenv("MallocLargeCache", raising=False)
    monkeypatch.delenv("AGENT_ANNOTATE_MALLOC_DEFAULT", raising=False)
    monkeypatch.setenv("ANNOTATE_STATE_DIR", str(tmp_path / "state"))
    assert stress.main(["--json", "--writes", "1"]) == 0
    assert reached


def test_server_memory_stays_flat_over_agent_writes(tmp_path, monkeypatch):
    monkeypatch.delenv("MallocLargeCache", raising=False)  # a caller's value would win over the default
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path / "logs")
    page, bus = tmp_path / "page", tmp_path / "bus" / "reviews"
    page.mkdir()
    bus.mkdir(parents=True)
    (page / "current.html").write_text('<h1 data-anchor-id="title">review</h1>')
    (page / "current.meta.json").write_text(json.dumps({"current": "v1", "history": [{"version": "v1"}]}))
    items = [{"id": f"c{i}", "anchor_id": "title", "text": f"{i} " + "x" * 4000, "author": "agent:seed",
              "created_at": "2026-12-01T00:00:00Z", "version": "v1", "status": "open", "replies": []} for i in range(2000)]
    (page / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"title": items}, "archived": {}}))
    port = _free_port()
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
