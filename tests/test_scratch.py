"""scripts/scratch.py: the per-run cap, the total cap and leased -> released -> deleting cleanup.

Sizes are in 4 KiB blocks (K): the scratch code counts allocation, and every file and record takes one.
"""

import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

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


def _python(code: str, base: Path):
    return subprocess.run([sys.executable, "-c", _LOAD + code], capture_output=True, text=True, timeout=60, env=_env(base))


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


# --- per-run cap -------------------------------------------------------------------------------

def test_per_run_cap_bounds_the_copy_as_it_writes_and_release_reclaims(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=5, each=3 * K)
    held = scratch.lease("perf", cap=12 * K, base=base, total=100 * K)
    with pytest.raises(scratch.CapExceeded, match="run cap"):
        held.copytree(source)
    assert held.used() <= held.cap  # never more than the cap on disk, even mid-copy
    assert held.release() > 0 and not held.path.exists() and list(base.glob("*.lease.json")) == []
    fits = scratch.lease("perf", cap=40 * K, base=base, total=100 * K)
    assert scratch.size(fits.copytree(source)) >= 15 * K and fits.check() <= 40 * K


def test_a_file_that_grows_during_the_copy_is_still_bounded(tmp_path):
    base = tmp_path / "scratch"
    source = tmp_path / "src"
    source.mkdir()
    big = source / "growing.bin"
    big.write_bytes(b"x" * 10)
    held = scratch.lease("perf", cap=1024 * K, base=base, total=4096 * K)
    stop = threading.Event()

    def grow():
        with big.open("ab") as fh:
            while not stop.is_set():
                fh.write(b"y" * 65536)
    writer = threading.Thread(target=grow)
    writer.start()
    try:
        time.sleep(0.2)
        with pytest.raises(scratch.CapExceeded):
            held.copytree(source)
    finally:
        stop.set()
        writer.join()
    assert held.used() <= held.cap


def test_empty_files_and_directories_are_charged(tmp_path):
    base = tmp_path / "scratch"
    source = tmp_path / "src"
    for n in range(20):
        (source / f"d{n}").mkdir(parents=True)
        (source / f"d{n}" / "empty").touch()
    held = scratch.lease("perf", cap=16 * K, base=base, total=100 * K)
    with pytest.raises(scratch.CapExceeded):
        held.copytree(source)


def test_copy_destinations_stay_inside_the_run(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    held = scratch.lease("perf", cap=100 * K, base=base, total=1000 * K)
    for dest in ("/tmp/escape", "../escape", "a/../../escape", "..", ".", ""):
        with pytest.raises(scratch.ScratchError, match="plain names"):
            held.copytree(source, dest)
    assert not (base / "escape").exists() and not (tmp_path / "escape").exists()
    assert (held.copytree(source, "pages/Some Project/slug") / "f0.bin").is_file()


def test_a_fifo_in_the_source_is_refused_without_hanging(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    os.mkfifo(source / "pipe")
    held = scratch.lease("perf", cap=100 * K, base=base, total=1000 * K)
    with pytest.raises(scratch.ScratchError, match="not a regular file"):
        held.copytree(source)


def test_a_run_that_grows_past_its_cap_is_revoked_by_the_next_admission(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("grow", cap=10 * K, pid=os.getpid(), base=base, total=100 * K)
    (held.path / "wal").write_bytes(b"x" * 15 * K)
    with pytest.raises(scratch.CapExceeded):
        held.check()
    other = scratch.lease("next", cap=10 * K, base=base, total=100 * K)
    assert not held.path.exists() and not (base / f"{held.name}.lease.json").exists()
    assert other.path.is_dir()


# --- watchdog and writers --------------------------------------------------------------------

def test_process_watchdog_stops_an_over_cap_run_and_exit_deletes_it(tmp_path):
    base = tmp_path / "scratch"
    proc = _python("held = s.lease_for_process('bench', cap=4 * 4096, interval=0.05, total=100 * 4096)\n"
                   "print(held.path, flush=True)\n"
                   "(held.path / 'grow').write_bytes(b'x' * 8 * 4096)\n"
                   "time.sleep(30)\n", base)
    assert proc.returncode != 0 and "KeyboardInterrupt" in proc.stderr and "passed its 16384-byte cap" in proc.stderr
    run = Path(proc.stdout.strip())
    assert run.parent == base and not run.exists() and list(base.glob("*.lease.json")) == []


def test_watchdog_kills_a_child_writer_that_ignores_sigint(tmp_path):
    """The bench and a wedged child server: both stopped within the grace, then the run is reclaimed."""
    base = tmp_path / "scratch"
    child = ("import signal, time, sys; signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
             "f = open(sys.argv[1], 'ab')\n"
             "while True:\n    f.write(b'x' * 65536); f.flush(); time.sleep(0.01)\n")
    proc = _python("import signal; signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                   "held = s.lease_for_process('bench', cap=256 * 4096, interval=0.05, grace=0.3, total=1000 * 4096)\n"
                   f"c = subprocess.Popen([sys.executable, '-c', {child!r}, str(held.path / 'db')])\n"
                   "print(held.path, c.pid, flush=True)\n"
                   "time.sleep(30)\n", base)
    assert proc.returncode == -signal.SIGKILL
    run, child_pid = proc.stdout.split()
    deadline = time.monotonic() + 5
    while not _gone(int(child_pid)) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert _gone(int(child_pid))
    scratch.lease("next", cap=K, base=base, total=1000 * K)
    assert not Path(run).exists() and list(base.glob("*.lease.json")) == [next(base.glob("next-*.lease.json"))]


def test_a_recorded_child_keeps_the_lease_live_and_is_stopped_before_the_delete(tmp_path):
    base = tmp_path / "scratch"
    proc = subprocess.Popen([sys.executable, "-c", _LOAD +
                             "held = s.lease_for_process('bench', cap=100 * 4096, interval=0.05, total=1000 * 4096)\n"
                             "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                             "print(held.path, c.pid, flush=True)\ntime.sleep(60)\n"],
                            stdout=subprocess.PIPE, text=True, env=_env(base))
    run, child_pid = proc.stdout.readline().split()
    run, child_pid = Path(run), int(child_pid)
    deadline = time.monotonic() + 5
    while not _record(base, run.name).get("writers") and time.monotonic() < deadline:
        time.sleep(0.05)
    assert [w[0] for w in _record(base, run.name)["writers"]] == [child_pid]
    proc.kill()  # the bench dies; its child keeps running
    proc.wait()
    scratch.reclaim(base)
    assert run.is_dir() and not _gone(child_pid)  # still live: a recorded writer runs
    _set(base, run.name, state="released")
    done = scratch.reclaim(base)
    assert [d["name"] for d in done] == [run.name] and "error" not in done[0]
    assert _gone(child_pid) and not run.exists()


def test_a_killed_owner_is_reclaimed_by_the_next_lease(tmp_path):
    base = tmp_path / "scratch"
    proc = subprocess.Popen([sys.executable, "-c", _LOAD +
                             "h = s.lease_for_process('bench', cap=100 * 4096, total=1000 * 4096)\n"
                             "(h.path / 'data').write_bytes(b'x' * 500)\nprint(h.path, flush=True)\ntime.sleep(60)\n"],
                            stdout=subprocess.PIPE, text=True, env=_env(base))
    run = Path(proc.stdout.readline().strip())
    proc.kill()
    proc.wait()
    assert run.is_dir()  # SIGKILL skips atexit
    scratch.lease("next", cap=K, base=base, total=1000 * K)
    assert not run.exists() and not (base / f"{run.name}.lease.json").exists()


def test_a_reused_pid_does_not_keep_a_lease_alive(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("x", cap=K, pid=os.getpid(), base=base, total=100 * K)
    _set(base, held.name, pid_start="Thu Jan  1 00:00:00 1970")  # this pid, but not the process that leased it
    assert [d["name"] for d in scratch.reclaim(base)] == [held.name] and not held.path.exists()


# --- total cap, policy and floor ---------------------------------------------------------------

def test_total_cap_refuses_admission_until_a_run_is_released(tmp_path):
    base = tmp_path / "scratch"
    a = scratch.lease("a", cap=40 * K, pid=os.getpid(), base=base, total=100 * K)
    b = scratch.lease("b", cap=40 * K, pid=os.getpid(), base=base, total=100 * K)
    with pytest.raises(scratch.CapExceeded, match="total cap 409600 bytes"):
        scratch.lease("c", cap=40 * K, base=base, total=100 * K)
    assert sorted(p.name for p in base.iterdir() if p.is_dir()) == sorted([a.name, b.name])  # refusal wrote nothing
    with pytest.raises(scratch.CapExceeded, match="between 1 and the total cap"):
        scratch.lease("huge", cap=200 * K, base=base, total=100 * K)
    a.release()
    c = scratch.lease("c", cap=40 * K, base=base, total=100 * K)
    assert c.path.is_dir() and b.path.is_dir()


def test_headroom_is_reserved_for_every_run(tmp_path):
    base = tmp_path / "scratch"
    scratch.lease("a", cap=30 * K, pid=os.getpid(), base=base, total=100 * K, headroom=10 * K)
    scratch.lease("b", cap=30 * K, pid=os.getpid(), base=base, total=100 * K, headroom=10 * K)
    with pytest.raises(scratch.CapExceeded, match="headroom"):  # 2 x 40K + records + 40K > 100K
        scratch.lease("c", cap=10 * K, base=base, total=100 * K, headroom=10 * K)


def test_concurrent_processes_never_overbook_the_total(tmp_path):
    base = tmp_path / "scratch"
    code = ("try:\n"
            "    h = s.lease('race', cap=30 * 4096, total=110 * 4096, ttl=60)\n"
            "    print('ok', h.name)\n"
            "except s.CapExceeded:\n"
            "    print('refused')\n")
    procs = [subprocess.Popen([sys.executable, "-c", _LOAD + code], stdout=subprocess.PIPE, text=True, env=_env(base))
             for _ in range(8)]
    results = [p.communicate(timeout=60)[0].split()[0] for p in procs]
    assert results.count("ok") == 3 and results.count("refused") == 5  # 3 x 30K + records fits 110K; 4 do not
    assert len(list(base.glob("*.lease.json"))) == 3


def test_the_root_keeps_one_policy(tmp_path):
    base = tmp_path / "scratch"
    scratch.lease("a", cap=K, base=base, total=100 * K)
    with pytest.raises(scratch.ScratchError, match="keeps"):
        scratch.lease("b", cap=K, base=base, total=1000 * K)
    assert json.loads((base / ".policy.json").read_text()) == {"total_cap": 100 * K, "floor": 0, "headroom": 0}


def test_unowned_bytes_count_against_the_total(tmp_path):
    base = tmp_path / "scratch"
    base.mkdir()
    (base / "left-by-hand").mkdir()
    (base / "left-by-hand" / "copy").write_bytes(b"x" * 50 * K)
    with pytest.raises(scratch.CapExceeded, match="reserved or in use"):
        scratch.lease("a", cap=60 * K, base=base, total=100 * K)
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
    # Lease all five while live (each lease() reclaims), then age four of them.
    live, dead, expired, released, crashed = (scratch.lease(n, cap=K, pid=os.getpid(), base=base, total=1000 * K)
                                              for n in ("live", "dead", "old", "rel", "crash"))
    for held in (dead, expired, released, crashed):
        (held.path / "data").write_bytes(b"x" * 50)
    _set(base, dead.name, pid=_dead_pid())
    _set(base, expired.name, pid=None, expires_at=time.time() - 1)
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


def test_a_directory_that_replaced_a_run_is_never_deleted(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("x", cap=K, base=base, total=100 * K)
    held.path.rename(base / "moved-aside")
    held.path.mkdir()
    (held.path / "recovered").write_text("precious")
    _set(base, held.name, state="released")
    done = scratch.reclaim(base)
    assert "not the directory this lease created" in done[0]["error"]
    assert (held.path / "recovered").read_text() == "precious" and (base / f"{held.name}.lease.json").exists()


def test_release_waits_for_a_running_copy(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("x", cap=K, base=base, total=100 * K)
    locked, finished = threading.Event(), []

    def copying():
        with scratch._flock(base / f".{held.name}.copy"):
            locked.set()
            time.sleep(0.5)
            finished.append(time.monotonic())

    thread = threading.Thread(target=copying)
    thread.start()
    locked.wait()
    held.release()
    assert time.monotonic() >= finished[0] and not held.path.exists()
    thread.join()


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
    locked, finished = threading.Event(), []

    def hold():
        with scratch._locked(base):
            locked.set()
            time.sleep(0.5)
            finished.append(time.monotonic())

    thread = threading.Thread(target=hold)
    thread.start()
    locked.wait()
    held.release()
    released_at = time.monotonic()
    thread.join()
    assert released_at >= finished[0] and not held.path.exists()


# --- never outside the root, never without a valid record --------------------------------------

def test_malformed_or_symlinked_records_are_reported_never_acted_on(tmp_path):
    base = tmp_path / "scratch"
    base.mkdir()
    victims = {"keep-0000beef": "{torn", "list-0000beef": "[]", "bare-0000beef": '{"state":"leased"}',
               "huge-0000beef": json.dumps({"state": "released", "cap": 1, "pid": 2 ** 70, "ino": 1, "dev": 1}),
               "nan-0000beef": '{"state": "leased", "cap": 1, "expires_at": NaN, "ino": 1, "dev": 1}'}
    for name, text in victims.items():
        (base / name).mkdir()
        (base / name / "data").write_text("precious")
        (base / f"{name}.lease.json").write_text(text)
    os.mkfifo(base / "pipe-0000beef.lease.json")  # must not block the reader
    outside = _page(tmp_path / "outside", files=1, each=10)
    (tmp_path / "forged.json").write_text(json.dumps({"state": "released", "cap": 10, "ino": 1, "dev": 1}))
    (base / "evil-0000beef.lease.json").symlink_to(tmp_path / "forged.json")
    (base / "evil-0000beef").symlink_to(outside)
    (base / ".lease.json").write_text(json.dumps({"state": "released", "cap": 10}))
    assert scratch.reclaim(base) == []
    for name in victims:
        assert (base / name / "data").read_text() == "precious"
    assert len(list(outside.iterdir())) == 1 and base.is_dir()
    assert len(scratch.status(base)["suspect_records"]) == 8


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
    (base / "alias-0000beef").symlink_to(live.path)
    for bad in (tmp_path / "outside", base / "alias-0000beef", base / ".." / "scratch", base):
        assert scratch.main(["release", str(bad)]) == 2
    assert live.path.is_dir()


def test_tools_that_take_a_destination_need_a_live_lease(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    live = scratch.lease("rehearsal", cap=10 * K, pid=os.getpid(), base=base, total=100 * K)
    assert scratch.held(live.path).cap == 10 * K
    for bad in (tmp_path / "anywhere", base, base / "missing-0000beef"):
        with pytest.raises(scratch.ScratchError, match="not a live scratch run"):
            scratch.held(bad)
    live.release()
    with pytest.raises(scratch.ScratchError):
        scratch.held(live.path)


# --- shell use and the contract ----------------------------------------------------------------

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
                         ("watchdog_interval_seconds", scratch.INTERVAL), ("sigkill_grace_seconds", scratch.GRACE)):
        assert f"{field}: {value}" in text, field
    # A '#' after a space starts a YAML comment; every value that holds one must be quoted.
    for line in text.splitlines():
        value = line.split(":", 1)[1] if ":" in line and not line.lstrip().startswith("#") else ""
        unquoted = value.split(" #", 1)[0].strip()
        assert "#" not in unquoted or unquoted.startswith(("'", '"')), line
