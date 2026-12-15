"""scripts/scratch.py: the per-run cap, the total cap and leased -> released -> deleting cleanup.

Sizes are in 4 KiB blocks (K): every file, directory and record costs at least one.
Process leases make their process the leader of its own process group, so they are only
taken in child processes here, never in the test process itself.
"""

import http.server
import importlib.util
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
_SPEC = importlib.util.spec_from_file_location("annotate_scratch", _SCRIPTS / "scratch.py")
scratch = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(scratch)
K = 4096
_LOAD = (f"import importlib.util, os, subprocess, sys, time\n"
         f"spec = importlib.util.spec_from_file_location('s', {str(_SCRIPTS / 'scratch.py')!r})\n"
         "s = importlib.util.module_from_spec(spec); spec.loader.exec_module(s)\n")


@pytest.fixture(autouse=True)
def _small_policy(monkeypatch):
    # CI volumes are small and fixtures are KiB-sized; the floor and headroom have their own tests.
    monkeypatch.setenv("ANNOTATE_SCRATCH_FLOOR", "0")
    monkeypatch.setenv("ANNOTATE_SCRATCH_HEADROOM", "0")


def _page(path: Path, files: int, each: int) -> Path:
    path.mkdir(parents=True)
    for n in range(files):
        (path / f"f{n}.bin").write_bytes(b"x" * each)
    return path


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _record(base: Path, name: str) -> dict:
    return json.loads((base / f"{name}.lease.json").read_text())


def _set(base: Path, name: str, **fields) -> None:
    scratch._write(base, f"{name}.lease.json", {**_record(base, name), **fields})


def _env(base: Path) -> dict:
    return {**os.environ, "ANNOTATE_SCRATCH_ROOT": str(base)}


def _python(code: str, base: Path, timeout: float = 60, **env):
    return subprocess.run([sys.executable, "-c", _LOAD + code], capture_output=True, text=True, timeout=timeout,
                          env={**_env(base), **env})


def _spawn(code: str, base: Path, **kwargs):
    return subprocess.Popen([sys.executable, "-c", _LOAD + code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=_env(base), **kwargs)


def _gone(pid: int, wait: float = 5) -> bool:
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


# --- per-run cap -------------------------------------------------------------------------------

def test_per_run_cap_bounds_the_copy_as_it_writes_and_release_reclaims(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=5, each=3 * K)
    held = scratch.lease("perf", cap=12 * K, base=base, total=1000 * K)
    with pytest.raises(scratch.CapExceeded, match="run cap"):
        held.copytree(source)
    assert held.used() <= held.cap  # never more than the cap on disk, even mid-copy
    assert held.release() > 0 and not held.path.exists() and list(base.glob("*.lease.json")) == []
    fits = scratch.lease("perf", cap=80 * K, base=base, total=1000 * K)
    assert scratch.size(fits.copytree(source)) >= 15 * K and fits.check() <= 80 * K


def test_a_file_that_grows_after_the_copy_began_is_still_bounded(tmp_path, monkeypatch):
    """The source passes any size check made before copying, then grows while it is read."""
    base = tmp_path / "scratch"
    source = tmp_path / "src"
    source.mkdir()
    grower = source / "growing.bin"
    grower.write_bytes(b"x" * (2 * K))
    held = scratch.lease("perf", cap=64 * K, base=base, total=1000 * K)
    real_read, grown = os.read, []

    def read(fd, n):
        if not grown:  # the copy has opened the source and started reading: now it grows
            grown.append(True)
            with grower.open("ab") as fh:
                fh.write(b"y" * (1024 * K))
        return real_read(fd, n)
    monkeypatch.setattr(scratch.os, "read", read)
    with pytest.raises(scratch.CapExceeded):
        held.copytree(source)
    monkeypatch.setattr(scratch.os, "read", real_read)
    assert grown and held.used() <= held.cap


def test_empty_files_and_directories_are_charged(tmp_path):
    base = tmp_path / "scratch"
    source = tmp_path / "src"
    for n in range(20):
        (source / f"d{n}").mkdir(parents=True)
        (source / f"d{n}" / "empty").touch()
    held = scratch.lease("perf", cap=32 * K, base=base, total=1000 * K)  # 20 x (dir + file) + page + run = 42 blocks
    with pytest.raises(scratch.CapExceeded):
        held.copytree(source)
    assert held.used() <= held.cap


def test_unmetered_copy_options_are_refused(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    held = scratch.lease("perf", cap=100 * K, base=base, total=1000 * K)
    for option in ({"symlinks": True}, {"copy_function": print}):
        with pytest.raises(scratch.ScratchError, match="not metered"):
            held.copytree(source, **option)


def test_copy_destinations_stay_inside_the_run_and_allow_real_names(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    held = scratch.lease("perf", cap=100 * K, base=base, total=1000 * K)
    for dest in ("/tmp/escape", "../escape", "a/../../escape", "..", ".", "", "a//b", "a\0b"):
        with pytest.raises(scratch.ScratchError, match="plain names"):
            held.copytree(source, dest)
    assert not (base / "escape").exists() and not (tmp_path / "escape").exists()
    assert (held.copytree(source, "pages/R&D/한국 page") / "f0.bin").is_file()


def test_the_copier_never_writes_through_a_link_in_the_run(tmp_path):
    base = tmp_path / "scratch"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "important").write_text("keep")
    source = _page(tmp_path / "src", files=1, each=10)
    held = scratch.lease("perf", cap=100 * K, base=base, total=1000 * K)
    (held.path / "state").symlink_to(outside)
    with pytest.raises(scratch.ScratchError, match="link"):
        held.copyfile(source / "f0.bin", "state/important")
    with pytest.raises(scratch.ScratchError, match="link"):
        held.copytree(source, "state", dirs_exist_ok=True)
    (held.path / "f.bin").symlink_to(outside / "important")
    with pytest.raises(scratch.ScratchError, match="link"):
        held.copyfile(source / "f0.bin", "f.bin")
    assert (outside / "important").read_text() == "keep" and sorted(p.name for p in outside.iterdir()) == ["important"]


def test_a_fifo_in_the_source_is_refused_without_hanging(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    os.mkfifo(source / "pipe")
    held = scratch.lease("perf", cap=100 * K, base=base, total=1000 * K)
    with pytest.raises(scratch.ScratchError, match="not a regular file"):
        held.copytree(source)


def test_copies_keep_modification_times(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    os.utime(source / "f0.bin", (1_700_000_000, 1_700_000_000))
    held = scratch.lease("perf", cap=100 * K, base=base, total=1000 * K)
    page = held.copytree(source)
    assert (page / "f0.bin").stat().st_mtime == 1_700_000_000
    assert page.stat().st_mtime_ns == source.stat().st_mtime_ns


def test_a_run_that_grows_past_its_cap_is_revoked_by_the_next_admission(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("grow", cap=10 * K, ttl=600, base=base, total=1000 * K)
    (held.path / "wal").write_bytes(b"x" * 15 * K)
    with pytest.raises(scratch.CapExceeded):
        held.check()
    other = scratch.lease("next", cap=10 * K, base=base, total=1000 * K)
    assert not held.path.exists() and not (base / f"{held.name}.lease.json").exists()
    assert other.path.is_dir()


# --- watchdog and process groups -----------------------------------------------------------------

def test_process_watchdog_stops_an_over_cap_run_and_exit_deletes_it(tmp_path):
    base = tmp_path / "scratch"
    proc = _python("held = s.lease_for_process('bench', cap=4 * 4096, interval=0.05, total=100 * 4096)\n"
                   "print(held.path, flush=True)\n"
                   "(held.path / 'grow').write_bytes(b'x' * 8 * 4096)\n"
                   "time.sleep(30)\n", base)
    assert proc.returncode != 0 and "KeyboardInterrupt" in proc.stderr and "passed its 16384-byte cap" in proc.stderr
    run = Path(proc.stdout.strip())
    assert run.parent == base and not run.exists() and list(base.glob("*.lease.json")) == []


def test_watchdog_kills_a_reparented_grandchild_that_ignores_sigint(tmp_path):
    """A bench, its server (dies on SIGINT) and the server's writer (ignores SIGINT, reparented): all stopped."""
    base = tmp_path / "scratch"
    writer = ("import signal, time, sys; signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
              "f = open(sys.argv[1], 'ab')\n"
              "while True:\n    f.write(b'x' * 65536); f.flush(); time.sleep(0.01)\n")
    server = ("import subprocess, sys, time\n"
              f"w = subprocess.Popen([sys.executable, '-c', {writer!r}, sys.argv[1]])\n"
              "print(w.pid, flush=True)\ntime.sleep(60)\n")
    proc = _python("import signal; signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                   "held = s.lease_for_process('bench', cap=256 * 4096, interval=0.05, grace=0.5, total=1000 * 4096)\n"
                   "print(held.path, flush=True)\n"
                   f"subprocess.Popen([sys.executable, '-c', {server!r}, str(held.path / 'db')])\n"
                   "time.sleep(30)\n", base)
    assert proc.returncode == -signal.SIGKILL, proc.stderr
    run, writer_pid = proc.stdout.split()
    assert _gone(int(writer_pid))
    scratch.lease("next", cap=K, base=base, total=1000 * K)
    assert not Path(run).exists()


def test_the_watchdog_does_not_wait_for_the_root_lock(tmp_path):
    base = tmp_path / "scratch"
    bench = _spawn("held = s.lease_for_process('bench', cap=16 * 4096, interval=0.05, grace=0.3, total=1000 * 4096)\n"
                   "print(held.path, flush=True)\n"
                   "sys.stdin = None; time.sleep(1)\n"
                   "(held.path / 'grow').write_bytes(b'x' * 64 * 4096)\n"
                   "time.sleep(30)\n", base)
    bench.stdout.readline()
    holder = _spawn(f"import fcntl\nfd = os.open({str(base / '.lock')!r}, os.O_RDWR)\nfcntl.flock(fd, fcntl.LOCK_EX)\n"
                    "print('locked', flush=True)\ntime.sleep(20)\n", base)
    assert holder.stdout.readline().strip() == "locked"
    try:
        started = time.monotonic()
        bench.wait(timeout=10)  # breach at ~1 s; SIGKILL 0.3 s later even though release cannot get the lock
        assert time.monotonic() - started < 6
    finally:
        holder.kill()
        holder.wait()


def test_a_running_group_member_keeps_the_lease_live_and_is_stopped_before_the_delete(tmp_path):
    base = tmp_path / "scratch"
    bench = _spawn("held = s.lease_for_process('bench', cap=100 * 4096, interval=0.05, total=1000 * 4096)\n"
                   "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                   "print(held.path, c.pid, flush=True)\ntime.sleep(60)\n", base)
    run, child = bench.stdout.readline().split()
    run, child = Path(run), int(child)
    bench.kill()  # the bench dies; its child keeps running in the group
    bench.wait()
    scratch.reclaim(base)
    assert run.is_dir() and not _gone(child, wait=0.2)  # still live: a group member runs
    _set(base, run.name, state="released")
    done = scratch.reclaim(base)
    assert [d["name"] for d in done] == [run.name] and "error" not in done[0]
    assert _gone(child) and not run.exists()


def test_a_killed_owner_is_reclaimed_by_the_next_lease(tmp_path):
    base = tmp_path / "scratch"
    bench = _spawn("h = s.lease_for_process('bench', cap=100 * 4096, total=1000 * 4096)\n"
                   "(h.path / 'data').write_bytes(b'x' * 500)\nprint(h.path, flush=True)\ntime.sleep(60)\n", base)
    run = Path(bench.stdout.readline().strip())
    bench.kill()
    bench.wait()
    assert run.is_dir()  # SIGKILL skips atexit
    scratch.lease("next", cap=K, base=base, total=1000 * K)
    assert not run.exists() and not (base / f"{run.name}.lease.json").exists()


def test_a_reused_pid_neither_keeps_a_lease_alive_nor_gets_signalled(tmp_path):
    base = tmp_path / "scratch"
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    try:
        held = scratch.lease("x", cap=K, base=base, total=100 * K)
        # The record names a live group leader, but with another start time: the id was reused.
        _set(base, held.name, pid=other.pid, pgid=other.pid, pid_start="Thu Jan  1 00:00:00 1970")
        assert [d["name"] for d in scratch.reclaim(base)] == [held.name] and not held.path.exists()
        assert other.poll() is None  # never signalled
        assert scratch._stop([[other.pid, None]], grace=0.1) is False and other.poll() is None  # unknown: no signal
    finally:
        other.kill()
        other.wait()


def test_a_process_lease_must_lead_its_group(tmp_path):
    proc = _python("c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                   "try:\n"
                   f"    s.lease('x', cap=4096, pid=c.pid, base={str(tmp_path / 'scratch')!r}, total=100 * 4096)\n"
                   "finally:\n    c.kill()\n", tmp_path / "scratch")
    assert proc.returncode != 0 and "does not lead" in proc.stderr


def test_attach_is_exclusive_and_hands_the_lease_back(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("rehearsal", cap=100 * K, ttl=600, base=base, total=1000 * K)
    first = _spawn(f"s.attach({str(held.path)!r})\nprint('attached', flush=True)\ntime.sleep(1.5)\n", base)
    assert first.stdout.readline().strip() == "attached"
    second = _python(f"s.attach({str(held.path)!r})\n", base)
    assert second.returncode != 0 and "in use" in second.stderr
    first.wait(timeout=10)
    record = _record(base, held.name)
    assert record["pid"] is None and record["pgid"] is None and held.path.is_dir()


# --- total cap, policy and floor ---------------------------------------------------------------

def test_total_cap_refuses_admission_until_a_run_is_released(tmp_path):
    base = tmp_path / "scratch"
    a = scratch.lease("a", cap=40 * K, ttl=600, base=base, total=110 * K)
    b = scratch.lease("b", cap=40 * K, ttl=600, base=base, total=110 * K)
    with pytest.raises(scratch.CapExceeded, match="total cap 450560 bytes"):
        scratch.lease("c", cap=40 * K, base=base, total=110 * K)
    assert sorted(p.name for p in base.iterdir() if p.is_dir()) == sorted([a.name, b.name])  # refusal wrote nothing
    with pytest.raises(scratch.CapExceeded, match="between 1 and the total cap"):
        scratch.lease("huge", cap=200 * K, base=base, total=110 * K)
    a.release()
    c = scratch.lease("c", cap=40 * K, base=base, total=110 * K)
    assert c.path.is_dir() and b.path.is_dir()


def test_headroom_is_reserved_for_every_run(tmp_path):
    base = tmp_path / "scratch"
    scratch.lease("a", cap=30 * K, ttl=600, base=base, total=104 * K, headroom=10 * K)
    scratch.lease("b", cap=30 * K, ttl=600, base=base, total=104 * K, headroom=10 * K)
    with pytest.raises(scratch.CapExceeded, match="headroom"):
        scratch.lease("c", cap=10 * K, base=base, total=104 * K, headroom=10 * K)


def test_headroom_covers_the_documented_detection_window():
    window = scratch.INTERVAL + scratch.SCAN_BUDGET + scratch.GRACE
    assert scratch.HEADROOM >= scratch.MAX_WRITE_RATE * window
    assert 3 * (scratch.DEFAULT_RUN_CAP + scratch.HEADROOM) <= scratch.DEFAULT_TOTAL_CAP


def test_concurrent_processes_never_overbook_the_total(tmp_path):
    base = tmp_path / "scratch"
    code = ("try:\n"
            "    h = s.lease('race', cap=30 * 4096, total=125 * 4096, ttl=60)\n"
            "    print('ok', h.name)\n"
            "except s.CapExceeded:\n"
            "    print('refused')\n")
    procs = [_spawn(code, base) for _ in range(8)]
    results = [p.communicate(timeout=60)[0].split()[0] for p in procs]
    # Each asks 30 + 2 blocks; the 3rd sees 60 + 4 others (64 + 32 <= 125), the 4th 90 + 5 (127 > 125).
    assert results.count("ok") == 3 and results.count("refused") == 5
    assert len(list(base.glob("*.lease.json"))) == 3


def test_real_writers_and_a_reclaimer_racing_never_pass_the_total(tmp_path):
    """Processes lease, copy real bytes and release while another reclaims in a loop; usage is sampled throughout."""
    base = tmp_path / "scratch"
    total = 400 * K
    source = _page(tmp_path / "src", files=6, each=8 * K)
    stray = base / "left-by-hand"
    stray.mkdir(parents=True)
    (stray / "keep").write_text("unowned")
    writer = (f"for _ in range(4):\n"
              f"    try:\n"
              f"        h = s.lease('w', cap=72 * 4096, total={total}, ttl=60)\n"
              f"    except s.CapExceeded:\n"
              f"        time.sleep(0.02); continue\n"
              f"    try:\n"
              f"        h.copytree({str(source)!r})\n"
              f"    except s.ScratchError:\n"
              f"        pass\n"
              f"    h.release()\n")
    reclaimer = "end = time.time() + 3\nwhile time.time() < end:\n    s.reclaim()\n"
    peak, stop = [0], threading.Event()

    def sample():
        while not stop.is_set():
            peak[0] = max(peak[0], scratch.size(base))
    sampler = threading.Thread(target=sample)
    sampler.start()
    try:
        procs = [_spawn(writer, base) for _ in range(6)] + [_spawn(reclaimer, base)]
        for p in procs:
            p.communicate(timeout=120)
            assert p.returncode == 0
    finally:
        stop.set()
        sampler.join()
    assert 0 < peak[0] <= total
    assert (stray / "keep").read_text() == "unowned" and list(base.glob("*.lease.json")) == []


def test_the_root_keeps_one_valid_policy(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_HEADROOM", str(-10 * 1024 ** 3))
    with pytest.raises(scratch.ScratchError, match="invalid scratch policy"):
        scratch.lease("a", cap=K, base=base, total=100 * K)
    monkeypatch.setenv("ANNOTATE_SCRATCH_HEADROOM", "0")
    with pytest.raises(scratch.ScratchError, match="invalid scratch policy"):
        scratch.lease("a", cap=K, base=base, total=100 * K, min_free=-1)
    assert not (base / ".policy.json").exists()
    scratch.lease("a", cap=K, base=base, total=100 * K)
    with pytest.raises(scratch.ScratchError, match="keeps"):
        scratch.lease("b", cap=K, base=base, total=1000 * K)
    assert json.loads((base / ".policy.json").read_text()) == {"total_cap": 100 * K, "floor": 0, "headroom": 0}


def test_unowned_bytes_count_against_the_total(tmp_path):
    base = tmp_path / "scratch"
    base.mkdir()
    (base / "left-by-hand").mkdir()
    (base / "left-by-hand" / "copy").write_bytes(b"x" * 60 * K)  # 61 blocks + policy + lock + 42 asked > 100
    with pytest.raises(scratch.CapExceeded, match="reserved or in use"):
        scratch.lease("a", cap=40 * K, base=base, total=100 * K)
    assert (base / "left-by-hand" / "copy").exists()  # counted, never deleted


def test_free_space_floor_refuses_admission(tmp_path):
    with pytest.raises(scratch.CapExceeded, match="floor"):
        scratch.lease("a", cap=K, base=tmp_path / "scratch", total=100 * K, min_free=10 ** 18)


def test_ttls_must_be_finite_and_positive(tmp_path):
    for ttl in (0, -1, float("nan"), float("inf")):
        with pytest.raises(scratch.ScratchError, match="ttl"):
            scratch.lease("a", cap=10, ttl=ttl, base=tmp_path / "scratch", total=100 * K)


# --- leased -> released -> deleting ----------------------------------------------------------

def test_released_deleting_dead_and_expired_runs_are_reclaimed_but_live_and_unknown_are_not(tmp_path):
    base = tmp_path / "scratch"
    live, dead, expired, released, crashed = (scratch.lease(n, cap=K, ttl=600, base=base, total=1000 * K)
                                              for n in ("live", "dead", "old", "rel", "crash"))
    for held in (dead, expired, released, crashed):
        (held.path / "data").write_bytes(b"x" * 50)
    gone = _dead_pid()
    _set(base, dead.name, pid=gone, pgid=gone)
    _set(base, expired.name, expires_at=time.time() - 1)
    # A release interrupted after "released", and a delete interrupted mid-way.
    _set(base, released.name, state="released")
    _set(base, crashed.name, state="deleting")
    stray = base / "not-a-lease"
    stray.mkdir()
    (stray / "keep").write_text("someone else's")
    done = {d["name"]: d for d in scratch.reclaim(base)}
    assert set(done) == {dead.name, expired.name, released.name, crashed.name}
    assert done[crashed.name]["reason"] == "deleting" and done[released.name]["reason"] == "released"
    assert all(d["freed"] > 0 and "error" not in d for d in done.values())
    assert live.path.is_dir() and _record(base, live.name)["state"] == "leased"
    assert (stray / "keep").read_text() == "someone else's"
    assert sorted(p.name for p in base.glob("*.lease.json")) == [f"{live.name}.lease.json"]


def test_whatever_replaced_a_run_is_never_deleted(tmp_path):
    base = tmp_path / "scratch"
    outside = _page(tmp_path / "outside", files=1, each=10)
    by_dir = scratch.lease("x", cap=K, base=base, total=100 * K)
    by_link = scratch.lease("y", cap=K, base=base, total=100 * K)
    by_dir.path.rename(base / "moved-aside")
    by_dir.path.mkdir()
    (by_dir.path / "recovered").write_text("precious")
    by_link.path.rmdir()
    by_link.path.symlink_to(outside)
    for held in (by_dir, by_link):
        _set(base, held.name, state="released")
    done = scratch.reclaim(base)
    assert len(done) == 2 and all("not the directory this lease created" in d["error"] for d in done)
    assert (by_dir.path / "recovered").read_text() == "precious" and by_link.path.is_symlink()
    assert len(list(outside.iterdir())) == 1


def test_release_waits_for_a_copy_running_in_another_process(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("x", cap=K, base=base, total=100 * K)
    copier = _spawn(f"import fcntl\nfd = os.open({str(base / f'.{held.name}.copy')!r}, os.O_RDWR | os.O_CREAT)\n"
                    "fcntl.flock(fd, fcntl.LOCK_EX)\nprint('copying', flush=True)\ntime.sleep(0.7)\n", base)
    assert copier.stdout.readline().strip() == "copying"
    started = time.monotonic()
    held.release()
    assert time.monotonic() - started >= 0.4 and not held.path.exists()
    copier.wait(timeout=10)


def test_read_only_and_locked_copies_are_still_deleted(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    (source / "sub").mkdir()
    (source / "sub" / "f").write_text("x")
    (source / "sub").chmod(0o500)
    try:
        held = scratch.lease("ro", cap=100 * K, base=base, total=1000 * K)
        held.copytree(source)
        if hasattr(os, "chflags") and hasattr(__import__("stat"), "UF_IMMUTABLE"):
            os.chflags(held.path / "page" / "f0.bin", __import__("stat").UF_IMMUTABLE)  # Finder "Locked"
        assert held.release() > 0 and not held.path.exists()
    finally:
        (source / "sub").chmod(0o700)


def test_release_deletes_even_when_the_record_cannot_be_written(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    held = scratch.lease("x", cap=10 * K, base=base, total=100 * K)
    (held.path / "data").write_bytes(b"x" * K)

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(scratch, "_write", full)
    assert held.release() > 0 and not held.path.exists()


def test_state_changes_wait_for_the_root_lock(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("x", cap=K, base=base, total=100 * K)
    holder = _spawn(f"import fcntl\nfd = os.open({str(base / '.lock')!r}, os.O_RDWR)\nfcntl.flock(fd, fcntl.LOCK_EX)\n"
                    "print('locked', flush=True)\ntime.sleep(0.7)\n", base)
    assert holder.stdout.readline().strip() == "locked"
    started = time.monotonic()
    held.release()
    assert time.monotonic() - started >= 0.4 and not held.path.exists()
    holder.wait(timeout=10)


# --- never outside the root, never without a valid record --------------------------------------

def test_malformed_or_symlinked_records_are_reported_never_acted_on(tmp_path):
    base = tmp_path / "scratch"
    base.mkdir()
    ok = {"cap": 1, "ino": 1, "dev": 1}
    victims = {"keep-0000beef": "{torn", "list-0000beef": "[]", "bare-0000beef": '{"state":"leased"}',
               "huge-0000beef": json.dumps({"state": "released", "pid": 2 ** 70, **ok}),
               "nan-0000beef": '{"state": "leased", "cap": 1, "expires_at": NaN, "ino": 1, "dev": 1}',
               "big-0000beef": json.dumps({"state": "leased", "expires_at": 10 ** 400, **ok}),
               "deep-0000beef": "[" * 100_000 + "]" * 100_000}
    for name, text in victims.items():
        (base / name).mkdir()
        (base / name / "data").write_text("precious")
        (base / f"{name}.lease.json").write_text(text)
    os.mkfifo(base / "pipe-0000beef.lease.json")  # must not block the reader
    outside = _page(tmp_path / "outside", files=1, each=10)
    (tmp_path / "forged.json").write_text(json.dumps({"state": "released", **ok}))
    (base / "evil-0000beef.lease.json").symlink_to(tmp_path / "forged.json")
    (base / "evil-0000beef").symlink_to(outside)
    (base / ".lease.json").write_text(json.dumps({"state": "released", "cap": 10}))
    released = scratch.lease("rel", cap=K, base=base, total=10 ** 9)  # a valid run next to them
    _set(base, released.name, state="released")
    assert [d["name"] for d in scratch.reclaim(base)] == [released.name] and not released.path.exists()
    for name in victims:
        assert (base / name / "data").read_text() == "precious"
    assert len(list(outside.iterdir())) == 1 and base.is_dir()
    assert len(scratch.status(base)["suspect_records"]) == 10


def test_a_symlinked_root_is_refused(tmp_path):
    target = _page(tmp_path / "elsewhere", files=1, each=10)
    (tmp_path / "scratch").symlink_to(target)
    with pytest.raises(scratch.ScratchError, match="not a symlink"):
        scratch.lease("a", cap=10, base=tmp_path / "scratch", total=100 * K)
    assert sorted(p.name for p in target.iterdir()) == ["f0.bin"]


def test_cli_release_refuses_paths_that_are_not_runs(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    live = scratch.lease("live", cap=10, base=base, total=100 * K)
    nested = tmp_path / "other" / "nested"
    nested.mkdir(parents=True)
    (base / "alias-0000beef").symlink_to(live.path)
    (base / "jump").symlink_to(nested)
    for bad in (tmp_path / "outside", base / "alias-0000beef", f"{base}/../scratch/{live.name}", base,
                f"{base}/jump/../{live.name}"):
        assert scratch.main(["release", str(bad)]) == 2
    assert live.path.is_dir()


def test_tools_that_take_a_destination_need_a_live_lease(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    live = scratch.lease("rehearsal", cap=10 * K, ttl=600, base=base, total=100 * K)
    assert scratch.held(live.path).cap == 10 * K
    for bad in (tmp_path / "anywhere", base, base / "missing-0000beef"):
        with pytest.raises(scratch.ScratchError, match="not a live scratch run"):
            scratch.held(bad)
    live.release()
    with pytest.raises(scratch.ScratchError):
        scratch.held(live.path)


# --- final review (review-r4.md) regressions: each fails on b9d6f37 ---------------------------------

def test_r4_4_process_identity_ignores_locale_and_time_zone(tmp_path):
    base = tmp_path / "scratch"
    ours = scratch._start(os.getpid())
    proc = _python(f"print(s._start({os.getpid()}))", base, TZ="Asia/Seoul", LC_ALL="ko_KR.UTF-8", LANG="ko_KR.UTF-8")
    assert proc.stdout.strip() == ours and ours.startswith(scratch._boot_id() + "|") and scratch._boot_id()


def test_confirm_1_boot_id_is_a_boot_uuid_not_a_clock_reading():
    # kern.boottime moves when the clock is set, so a live run would look gone; a per-boot UUID does not.
    assert re.fullmatch(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}", scratch._boot_id())


def test_r4_4_a_reclaim_in_another_time_zone_keeps_a_live_run(tmp_path):
    base = tmp_path / "scratch"
    bench = _spawn("h = s.lease_for_process('bench', cap=100 * 4096, total=1000 * 4096)\n"
                   "print(h.path, flush=True)\ntime.sleep(30)\n", base, start_new_session=True)
    run = Path(bench.stdout.readline().strip())
    try:
        proc = _python("print(s.reclaim())", base, TZ="Asia/Seoul", LC_ALL="ko_KR.UTF-8")
        assert proc.returncode == 0 and run.is_dir(), proc.stdout + proc.stderr
    finally:
        bench.kill()
        bench.wait()


def test_r4_5_a_copy_with_no_budget_left_creates_nothing(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    held = scratch.lease("tight", cap=K, base=base, total=1000 * K)  # the run dir alone uses the one block
    with pytest.raises(scratch.CapExceeded):
        held.copyfile(source / "f0.bin", "f0.bin")
    assert list(held.path.iterdir()) == [] and held.used() <= held.cap


def test_r4_6_two_runs_filled_to_cap_never_pass_the_total(tmp_path):
    base = tmp_path / "scratch"
    total, cap = 85 * K, 40 * K
    runs = [scratch.lease("a", cap=cap, ttl=600, base=base, total=total)]
    try:
        runs.append(scratch.lease("b", cap=cap, ttl=600, base=base, total=total))
    except scratch.CapExceeded:
        pass  # its metadata does not fit beside the first run
    for n, held in enumerate(runs):
        with pytest.raises(scratch.CapExceeded):
            held.copytree(_page(tmp_path / f"src{n}", files=50, each=K))  # fill to the cap
    assert scratch.size(base) <= total


def test_r4_7_rehearsal_refuses_a_symlinked_pages_dir(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    rehearsal = _rehearsal_module()
    archive = tmp_path / "archive"
    (archive / "R&D" / ".pg.partial").mkdir(parents=True)
    (archive / "R&D" / ".pg.partial" / "precious").write_text("keep")
    live_state = tmp_path / "live-state"
    live_state.mkdir()
    (live_state / "R&D.json").write_text(json.dumps({"slugs": {"pg": {"slug_dir": str(_page(tmp_path / "pg", 1, 10))}}}))
    monkeypatch.setattr(rehearsal, "LIVE_STATE", live_state)
    dest = scratch.lease("rehearsal", cap=100 * K, ttl=600, base=base, total=1000 * K).path
    (dest / "pages").symlink_to(archive)
    with pytest.raises(rehearsal.scratch.ScratchError, match="link"):
        rehearsal.copy(dest, set())
    assert (archive / "R&D" / ".pg.partial" / "precious").read_text() == "keep"


def test_r4_8_attach_refuses_a_directory_that_replaced_the_run(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("rehearsal", cap=100 * K, ttl=600, base=base, total=1000 * K)
    held.path.rename(base / "moved-aside")
    held.path.mkdir()
    proc = _python(f"s.attach({str(held.path)!r})", base)
    assert proc.returncode != 0 and "not the directory this lease created" in proc.stderr


def test_r4_9_an_unreadable_subtree_does_not_block_cleanup(tmp_path):
    base = tmp_path / "scratch"
    first = scratch.lease("x", cap=100 * K, ttl=600, base=base, total=1000 * K)
    second = scratch.lease("y", cap=100 * K, ttl=600, base=base, total=1000 * K)
    (first.path / "sub").mkdir()
    (first.path / "sub" / "data").write_bytes(b"x" * K)
    (first.path / "sub").chmod(0o000)
    for held in (first, second):
        _set(base, held.name, state="released")
    done = {d["name"]: d for d in scratch.reclaim(base)}
    assert set(done) == {first.name, second.name} and not any("error" in d for d in done.values())
    assert not first.path.exists() and not second.path.exists()


def test_r4_11_a_pipeline_sibling_in_the_group_survives_the_bench(tmp_path):
    base = tmp_path / "scratch"
    bench = _spawn("sib = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                   "print(sib.pid, flush=True)\n"
                   "h = s.lease_for_process('bench', cap=100 * 4096, total=1000 * 4096)\n", base, start_new_session=True)
    sibling = int(bench.stdout.readline())
    try:
        bench.wait(timeout=30)
        assert bench.returncode == 0 and not _gone(sibling, wait=0.5)  # like `bench | tee`: tee keeps running
    finally:
        os.kill(sibling, signal.SIGKILL)


def test_r4_12_a_failed_replacement_keeps_the_good_copy(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10 * K)
    held = scratch.lease("x", cap=15 * K, base=base, total=1000 * K)
    held.copyfile(source / "f0.bin", "bus.ndjson")
    with pytest.raises(scratch.CapExceeded):
        held.copyfile(source / "f0.bin", "bus.ndjson")  # old and new cannot both fit
    assert (held.path / "bus.ndjson").read_bytes() == b"x" * 10 * K
    assert sorted(p.name for p in held.path.iterdir()) == ["bus.ndjson"]


def test_r4_13_a_breached_attachment_is_released_not_handed_back(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("rehearsal", cap=64 * K, ttl=600, base=base, total=1000 * K)
    proc = _python(f"h = s.attach({str(held.path)!r}, interval=0.05)\n"
                   "big = h.path / 'wal'\n"
                   "big.write_bytes(b'x' * 128 * 4096)\n"
                   "try:\n    time.sleep(30)\n"
                   "except KeyboardInterrupt:\n    big.unlink()  # back under the cap before exit\n", base)
    assert proc.returncode in (0, 1, -signal.SIGINT, -signal.SIGKILL), proc.stderr
    scratch.lease("next", cap=K, base=base, total=1000 * K)
    assert not held.path.exists()  # deleted, though it shrank below its cap


def test_r4_14_a_tmp_root_override_names_the_same_root(tmp_path, monkeypatch):
    if not os.path.islink("/tmp"):
        pytest.skip("/tmp is not a link here")
    name = f"aa-scratch-test-{os.getpid()}-{time.time_ns()}"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", f"/tmp/{name}")
    try:
        held = scratch.lease("x", cap=K, ttl=600, total=1000 * K)
        assert scratch.held(Path(held.path).resolve()).name == held.name
        assert scratch.held(f"/tmp/{name}/{held.name}").name == held.name
        held.release()
    finally:
        import shutil
        shutil.rmtree(os.path.realpath(f"/tmp/{name}"), ignore_errors=True)


def test_r4_15_the_documented_rehearsal_lease_fits_the_default_policy():
    doc = (_SCRIPTS / "store_rehearsal.py").read_text()
    cap = scratch._bytes(re.search(r"scratch\.py lease rehearsal --cap (\S+?)`", doc)[1])
    assert cap + scratch.HEADROOM + scratch.META + 4 * K <= scratch.DEFAULT_TOTAL_CAP


def test_r4_2_a_blocked_stderr_does_not_delay_the_stop(tmp_path):
    base = tmp_path / "scratch"
    started = time.monotonic()
    proc = _python("import threading\n"
                   "class Stuck:\n"
                   "    def write(self, _):\n        threading.Event().wait()\n"
                   "    def flush(self):\n        threading.Event().wait()\n"
                   "sys.stderr = Stuck()\n"
                   "h = s.lease_for_process('bench', cap=16 * 4096, interval=0.05, grace=0.5, total=1000 * 4096)\n"
                   "print(h.path, flush=True)\n"
                   "(h.path / 'grow').write_bytes(b'x' * 64 * 4096)\n"
                   "time.sleep(30)\n", base, timeout=25)
    assert proc.returncode in (-signal.SIGINT, -signal.SIGKILL) and time.monotonic() - started < 15


def test_r4_3_ownership_is_kept_when_the_writers_do_not_stop(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("rehearsal", cap=100 * K, ttl=600, base=base, total=1000 * K)
    proc = _python(f"h = s.attach({str(held.path)!r})\n"
                   "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],\n"
                   "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                   "print(c.pid, flush=True)\n"
                   "time.sleep(0.3)\n"
                   "s._stop = lambda *a, **k: False  # the writer will not exit\n", base)
    child = int(proc.stdout.split()[0])
    try:
        assert not _gone(child, wait=0.2)  # the writer is still running after the tool exited
        record = _record(base, held.name)
        assert record["pgid"] is not None and record["pid"] is not None  # not handed back as a shell lease
    finally:
        try:
            os.kill(child, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _rehearsal_module():
    spec = importlib.util.spec_from_file_location("annotate_store_rehearsal", _SCRIPTS / "store_rehearsal.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- rehearsal, shell use and the contract -------------------------------------------------------

def test_rehearsal_wraps_after_last_port(tmp_path, monkeypatch):
    rehearsal = _rehearsal_module()
    run = scratch.lease("rehearsal", cap=100 * K, ttl=600, base=tmp_path / "scratch")
    monkeypatch.setattr(rehearsal.scratch, "attach", lambda _: run)
    for name in ("p/one", "p/two", "q/three"):
        (run.path / "pages" / name).mkdir(parents=True)
    replay = Mock(return_value="ok")
    monkeypatch.setattr(rehearsal, "rehearse", replay)
    assert rehearsal.main(["run", str(run.path), "--port", "18799"]) == 0
    assert [call.args[-1] for call in replay.call_args_list] == [18799, 18700, 18701]


@pytest.mark.parametrize("mismatch", ["pid", "directory", "argv", "exited"])
def test_rehearsal_checks_child_and_page_before_replay(tmp_path, monkeypatch, mismatch):
    rehearsal = _rehearsal_module()
    child = Mock(pid=123)
    child.poll.return_value = 1 if mismatch == "exited" else None

    def spawn(args, **kwargs):
        child.args = args
        return child

    monkeypatch.setattr(rehearsal.subprocess, "Popen", spawn)
    monkeypatch.setattr(rehearsal.cli, "_port_is_free", lambda port: True)
    monkeypatch.setattr(rehearsal.cli, "_wait_listening", lambda *args, **kwargs: True)
    monkeypatch.setattr(rehearsal.cli, "_process_argv", lambda pid: child.args[:-1] if mismatch == "argv" else child.args)
    monkeypatch.setattr(rehearsal.cli, "_server_capabilities", lambda port: {
        "pid": 456 if mismatch == "pid" else child.pid, "port": port,
        "slug_dir": str(tmp_path / "other" if mismatch == "directory" else tmp_path)})
    with pytest.raises(RuntimeError, match="identity mismatch"):
        with rehearsal._serve({}, tmp_path, tmp_path.name, tmp_path / "bus", 18799):
            pytest.fail("unverified child accepted")
    child.terminate.assert_called_once()
    child.wait.assert_called_once()


def test_rehearsal_never_posts_to_a_replacement_returning_http_200(tmp_path):
    from test_port_identity import listener

    rehearsal = _rehearsal_module()
    requests = []

    class Replacement(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            requests.append((self.command, self.path, self.headers.get("X-Annotate-Identity")))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_POST = do_GET

    with listener(Replacement) as port:
        identity = {"pid": 123, "port": port, "slug_dir": str(tmp_path)}
        child = Mock(pid=123)
        child.poll.return_value = None
        with pytest.raises(RuntimeError, match="identity changed"):
            rehearsal._call(child, identity, "POST", "/api/rounds/submit", {})
    assert requests == [("GET", "/api/capabilities", "1")]


def test_rehearsal_run_ignores_staged_registries(tmp_path):
    base = tmp_path / "scratch"
    dest = scratch.lease("rehearsal", cap=8 << 20, ttl=600, base=base).path
    original = tmp_path / "original"
    page = dest / "pages" / "test_project" / "demo"
    for directory in (original, page):
        directory.mkdir(parents=True)
        (directory / "comments.json").write_text('{"schema_version":2,"anchors":{}}')
        (directory / "current.meta.json").write_text('{"current":"v1","history":[{"version":"v1"}]}')
    before = {p.name: p.read_bytes() for p in original.iterdir()}
    (dest / "state").mkdir()
    record = {"slug_dir": str(original), "bus_file": str(original / "bus.ndjson"), "owner_session": "original"}
    staged = json.dumps({"project": "test_project", "slugs": {"demo": record}})
    (dest / "state/test_project.json").write_text(staged)
    with socket.socket() as probe:
        for port in range(18799, 18699, -1):
            try:
                probe.bind(("127.0.0.1", port))
                break
            except OSError:
                continue
        else:
            pytest.skip("no free rehearsal port")
    proc = subprocess.run([sys.executable, str(_SCRIPTS / "store_rehearsal.py"), "run", str(dest),
                           "--port", str(port)], env=_env(base), capture_output=True, text=True, timeout=60)
    assert {p.name: p.read_bytes() for p in original.iterdir()} == before
    assert proc.returncode == 0 and "demo ok" in proc.stdout, (proc.stdout, proc.stderr)
    assert (page / "rounds.ndjson").read_text().strip()
    assert "round_submitted" in (dest / "bus/test_project/demo.ndjson").read_text()
    assert list(page.glob("page.db.off-*")) and not (page / "page.db").exists()


def test_rehearsal_builds_only_selected_adopted_records(tmp_path, monkeypatch, capsys):
    rehearsal = _rehearsal_module()
    run = scratch.lease("rehearsal", cap=100 * K, ttl=600, base=tmp_path / "scratch")
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(run.base))
    monkeypatch.setattr(rehearsal.scratch, "attach", lambda _: run)
    page = run.path / "pages/My_Project/demo"
    page.mkdir(parents=True)
    (page.parent / "other").mkdir()
    run.write("raw-state/My Project.json", b'{"slugs":{"demo":{"owner_session":"original"}}}')
    run.write("raw-state/monitor-offsets/My Project/demo.offset", b"12")
    rehearsal.adopt(run.path)
    run.write("state/alias.json", b'{"project":"My Project","slugs":{"demo":{"slug_dir":"/original"}}}')

    def inspect(env, project, directory, bus_dir, port):
        state = Path(env["ANNOTATE_STATE_DIR"])
        assert list(state.glob("*.json")) == [state / "My Project.json"]
        assert (state / "monitor-offsets/My Project/demo.offset").read_bytes() == b"12"
        assert (project, directory, bus_dir) == ("My Project", page, run.path / "bus/My Project")
        assert json.loads((state / "My Project.json").read_text())["slugs"] == {
            "demo": {"slug_dir": str(page), "bus_file": str(bus_dir / "demo.ndjson"), "transport": "local"}}
        return "demo ok"

    monkeypatch.setattr(rehearsal, "rehearse", inspect)
    assert rehearsal.main(["run", str(run.path), "demo"]) == 0
    assert "demo ok" in capsys.readouterr().out


@pytest.mark.parametrize("linked", ["pages", "pages/p", "pages/p/demo", "pages/p/demo/.review-drafts",
                                    "state", "state/deliveries", "bus/p", "bus-archive", "bin", "config",
                                    "bin/orca", "config/projects.toml", "pages/p/demo/comments.json"])
def test_rehearsal_rejects_links_before_any_writes(tmp_path, monkeypatch, linked):
    rehearsal = _rehearsal_module()
    run = scratch.lease("rehearsal", cap=100 * K, ttl=600, base=tmp_path / "scratch")
    monkeypatch.setattr(rehearsal.scratch, "attach", lambda _: run)
    original = tmp_path / "original"
    target = run.path / linked
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.name in ("orca", "projects.toml", "comments.json"):
        original.write_text("unchanged")
        target.hardlink_to(original)
    else:
        original.mkdir()
        target.symlink_to(original)
    with pytest.raises(SystemExit, match="linked"):
        rehearsal.main(["run", str(run.path)])
    if original.is_dir():
        assert not list(original.iterdir())
    else:
        assert original.read_text() == "unchanged"
    assert not (run.path / "bin/orca").exists() or linked == "bin/orca"


def test_rehearsal_copy_publishes_only_complete_pages(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    spec = importlib.util.spec_from_file_location("annotate_store_rehearsal", _SCRIPTS / "store_rehearsal.py")
    rehearsal = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rehearsal)
    live_state = tmp_path / "live-state"
    live_state.mkdir()
    page = _page(tmp_path / "live-page", files=3, each=40 * K)
    (live_state / "R&D.json").write_text(json.dumps({"slugs": {"pg": {"slug_dir": str(page)}}}))
    monkeypatch.setattr(rehearsal, "LIVE_STATE", live_state)
    dest = scratch.lease("rehearsal", cap=110 * K, ttl=600, base=base, total=1000 * K).path
    with pytest.raises(rehearsal.scratch.CapExceeded):
        rehearsal.copy(dest, set())
    assert not (dest / "pages" / "R&D" / "pg").exists()  # the partial copy was not published
    (page / "f2.bin").unlink()
    rehearsal.copy(dest, set())
    assert sorted(p.name for p in (dest / "pages" / "R&D").iterdir()) == ["pg"]
    assert sorted(p.name for p in (dest / "pages" / "R&D" / "pg").iterdir()) == ["f0.bin", "f1.bin"]


def test_cli_lease_copy_status_release(tmp_path, monkeypatch, capsys):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    source = _page(tmp_path / "src", files=2, each=100)
    (source / "server.lock").write_text("skip me")
    assert scratch.main(["lease", "perf", "--cap", "64k", "--copy", str(source)]) == 0
    run = Path(capsys.readouterr().out.strip())
    assert sorted(p.name for p in (run / "page").iterdir()) == ["f0.bin", "f1.bin"]
    assert _record(base, run.name)["expires_at"] > time.time()
    assert scratch.main(["lease", "big", "--cap", "64k", "--copy", str(_page(tmp_path / "big", 3, 40 * K))]) == 2
    assert [r["name"] for r in scratch.status(base)["runs"]] == [run.name]  # the refused copy left nothing
    capsys.readouterr()
    assert scratch.main(["release", str(run)]) == 0 and not run.exists()


def test_release_process_leases_frees_each_fixture_in_turn(tmp_path):
    base = tmp_path / "scratch"
    proc = _python("for n in range(5):\n"
                   "    s.lease_for_process('fixture', cap=40 * 4096, total=100 * 4096)\n"
                   "    s.release_process_leases()\n"
                   "print('done')\n", base)
    assert proc.stdout.strip() == "done", proc.stderr


def test_opt_in_contract_matches_the_code():
    text = (Path(__file__).resolve().parents[1] / "opt-in-contract.yaml").read_text()
    for key in ("managed_paths", "retention_budget", "cost_budget", "admission_lane", "merge_route",
                "release_authority", "recovery_owner"):
        assert re.search(rf"^{key}:", text, re.M), key
    assert "root_darwin: /private/tmp/agent-annotate-scratch" in text and "root_linux: /tmp/agent-annotate-scratch" in text
    for field, value in (("per_run_cap_bytes", scratch.DEFAULT_RUN_CAP), ("headroom_bytes", scratch.HEADROOM),
                         ("total_cap_bytes", scratch.DEFAULT_TOTAL_CAP), ("free_space_floor_bytes", scratch.DEFAULT_FLOOR),
                         ("shell_lease_ttl_seconds", scratch.DEFAULT_TTL), ("process_lease_ttl_seconds", scratch.PROCESS_TTL),
                         ("watchdog_interval_seconds", scratch.INTERVAL), ("scan_budget_seconds", scratch.SCAN_BUDGET),
                         ("sigkill_grace_seconds", scratch.GRACE), ("max_write_rate_bytes_per_second", scratch.MAX_WRITE_RATE)):
        assert f"{field}: {value}" in text, field
    for residual in ("#10", "#11", "#12", "#13"):
        assert f"review_round_3: '{residual}" in text, residual
    for residual in ("#1", "#2", "#10"):
        assert f"review_round_4: '{residual} " in text, residual
    assert f"metadata_per_run_bytes: {scratch.META}" in text
    # A '#' after a space starts a YAML comment; every value that holds one must be quoted.
    for line in text.splitlines():
        value = line.split(":", 1)[1] if ":" in line and not line.lstrip().startswith("#") else ""
        unquoted = value.split(" #", 1)[0].strip()
        assert "#" not in unquoted or unquoted.startswith(("'", '"')), line
