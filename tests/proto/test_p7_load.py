"""P7 load: 22 page servers on one Mac. A page's pooled worker leaves when idle, one page warms at a time per Mac, Running's
Mac-wide reads (orca, ssh, sysctl, wmill) are shared by every server, and the minute check asks api/poll first."""

import json
import threading
import time
import types
from pathlib import Path

import agent_annotate.proto_data as P
from agent_annotate.proto_data import running


class Pool:
    def __init__(self):
        self.down = False

    def shutdown(self, wait=True):
        self.down = True


def test_an_idle_worker_leaves_and_one_in_use_stays(monkeypatch):
    pool = Pool()
    monkeypatch.setattr(P, "_pool", pool)
    monkeypatch.setattr(P, "_used", time.time())
    monkeypatch.setattr(P, "_read", 0.0)
    assert not P._retire(pool) and not pool.down  # a build a moment ago: it stays
    assert P._retire(pool, reads=True) and pool.down and P._pool is None  # after warm, no read asked it: it leaves
    again = Pool()
    monkeypatch.setattr(P, "_pool", again)
    monkeypatch.setattr(P, "_used", time.time() - P.IDLE - 1)
    assert P._retire(again) and again.down  # idle IDLE seconds: it leaves
    assert P._retire(pool)  # a pool already replaced is gone, whatever its times


def test_one_page_warms_at_a_time_on_a_mac(tmp_path, monkeypatch):
    from agent_annotate.proto_data import frame, prebuilt
    now, most, done = [0], [0], []
    lock = threading.Lock()

    def warm(pages, areas, build):
        def run():
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.05)
            with lock:
                now[0] -= 1
            done.append(pages[0])
        t = threading.Thread(target=run)
        t.start()
        return t
    monkeypatch.setattr(prebuilt, "warm", warm)
    monkeypatch.setattr(prebuilt, "pages", lambda d: [Path(d)])
    monkeypatch.setattr(frame, "prime", lambda d: None)
    monkeypatch.setattr(running, "prime", lambda d: None)
    monkeypatch.setattr(P, "_pool", None)
    for i in range(4):
        P.warm(tmp_path / f"page-{i}")
    for _ in range(200):
        if len(done) == 4:
            break
        time.sleep(0.01)
    assert len(done) == 4 and most[0] == 1


def test_running_reads_every_pages_sources_once_per_mac(tmp_path, monkeypatch):
    calls = []
    from agent_annotate import paths
    monkeypatch.setattr(paths, "STATE_DIR", paths.STATE_DIR / tmp_path.name)

    def workers():
        calls.append(1)
        time.sleep(0.05)
        return {"M1 Max": {"ok": True, "workers": []}}
    got = []
    ts = [threading.Thread(target=lambda: got.append(running.mac_wide("w", workers))) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(calls) == 1 and all(g == {"M1 Max": {"ok": True, "workers": []}} for g in got)  # eight servers, one read
    old = time.time() - running.TTL
    import os
    os.utime(paths.STATE_DIR / "next-running" / "w.json", (old, old))
    running.mac_wide("w", workers)
    assert len(calls) == 2  # half a minute on: read again


def test_running_shares_workers_load_and_jobs(tmp_path, monkeypatch):
    from agent_annotate import paths
    monkeypatch.setattr(paths, "STATE_DIR", paths.STATE_DIR / tmp_path.name)
    for name in ("workers", "jobs", "machine_load", "orca_history", "sessions"):
        monkeypatch.setattr(running, name, lambda n=name: {"read": n})
    for name in ("board", "prs", "hours", "analytics", "board_dir", "group_work"):
        monkeypatch.setattr(running, name, lambda *a, **k: {})
    monkeypatch.setattr(running, "project", lambda d: "fld")
    running._compute(tmp_path)
    assert sorted(p.name for p in (paths.STATE_DIR / "next-running").glob("*.json")) == ["jobs.json", "load.json", "workers.json"]


def test_the_minute_check_asks_api_poll_before_reading_the_metadata():
    js = (Path(P.__file__).parents[1] / "web" / "proto" / "frame.js").read_text()
    assert "api('api/poll?u=' + encodeURIComponent(u))" in js and "let [m, cp] = await Promise.all([metaRead()" in js
