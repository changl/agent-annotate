"""scripts/scratch.py: the per-run cap, the total cap and leased -> released -> deleting cleanup."""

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
_LOAD = (f"import importlib.util, sys, time\n"
         f"spec = importlib.util.spec_from_file_location('s', {str(_SCRIPTS / 'scratch.py')!r})\n"
         "s = importlib.util.module_from_spec(spec); spec.loader.exec_module(s)\n")


@pytest.fixture(autouse=True)
def _no_floor(monkeypatch):
    monkeypatch.setenv("ANNOTATE_SCRATCH_FLOOR", "0")  # CI volumes are small; the floor has its own test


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


def _python(code: str, base: Path, **kwargs):
    return subprocess.run([sys.executable, "-c", _LOAD + code], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "ANNOTATE_SCRATCH_ROOT": str(base)}, **kwargs)


# --- per-run cap -------------------------------------------------------------------------------

def test_per_run_cap_bounds_the_copy_as_it_writes_and_release_reclaims(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=5, each=300)  # 1500 bytes
    held = scratch.lease("perf", cap=1000, base=base, total=10_000)
    with pytest.raises(scratch.CapExceeded, match="run cap"):
        held.copytree(source)
    assert held.used() <= 1000  # never more than the cap on disk, even mid-copy
    held.release()
    assert not held.path.exists() and list(base.glob("*.lease.json")) == []
    fits = scratch.lease("perf", cap=2000, base=base, total=10_000)
    assert scratch.size(fits.copytree(source)) == 1500 and fits.check() == 1500


def test_a_file_that_grows_between_check_and_copy_is_still_bounded(tmp_path):
    base = tmp_path / "scratch"
    source = tmp_path / "src"
    source.mkdir()
    big = source / "growing.bin"
    big.write_bytes(b"x" * 10)
    held = scratch.lease("perf", cap=4 * 1024 * 1024, base=base, total=10 * 1024 * 1024)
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


def test_copy_destinations_stay_inside_the_run(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    held = scratch.lease("perf", cap=1000, base=base, total=10_000)
    for dest in ("/tmp/escape", "../escape", "a/../../escape", "..", ".", "a/b", ""):
        with pytest.raises(scratch.ScratchError, match="one plain name"):
            held.copytree(source, dest)
    assert not (base / "escape").exists() and not (tmp_path / "escape").exists()


def test_a_run_that_grows_past_its_cap_is_revoked_by_the_next_admission(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("grow", cap=1000, pid=os.getpid(), base=base, total=10_000)
    (held.path / "wal").write_bytes(b"x" * 1500)
    with pytest.raises(scratch.CapExceeded):
        held.check()
    other = scratch.lease("next", cap=1000, base=base, total=10_000)
    assert not held.path.exists() and not (base / f"{held.name}.lease.json").exists()
    assert other.path.is_dir()


def test_process_watchdog_stops_an_over_cap_run_and_exit_deletes_it(tmp_path):
    base = tmp_path / "scratch"
    proc = _python("held = s.lease_for_process('bench', cap=1000, interval=0.05, total=10_000)\n"
                   "print(held.path, flush=True)\n"
                   "(held.path / 'grow').write_bytes(b'x' * 2000)\n"
                   "time.sleep(30)\n", base)
    assert proc.returncode != 0 and "KeyboardInterrupt" in proc.stderr and "passed its 1000-byte cap" in proc.stderr
    run = Path(proc.stdout.strip())
    assert run.parent == base and not run.exists() and list(base.glob("*.lease.json")) == []


def test_watchdog_deletes_and_kills_when_sigint_is_ignored(tmp_path):
    base = tmp_path / "scratch"
    proc = _python("import signal; signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                   "held = s.lease_for_process('bench', cap=1000, interval=0.05, grace=0.3, total=10_000)\n"
                   "print(held.path, flush=True)\n"
                   "(held.path / 'grow').write_bytes(b'x' * 2000)\n"
                   "time.sleep(30)\n", base)
    assert proc.returncode == -signal.SIGKILL
    run = Path(proc.stdout.strip())
    assert not run.exists() and list(base.glob("*.lease.json")) == []


# --- total cap and floor ---------------------------------------------------------------------

def test_total_cap_refuses_admission_until_a_run_is_released(tmp_path):
    base = tmp_path / "scratch"
    a = scratch.lease("a", cap=4000, pid=os.getpid(), base=base, total=10_000)
    b = scratch.lease("b", cap=4000, pid=os.getpid(), base=base, total=10_000)
    with pytest.raises(scratch.CapExceeded, match="total cap 10000 bytes: 8000 reserved"):
        scratch.lease("c", cap=4000, base=base, total=10_000)
    assert sorted(p.name for p in base.iterdir() if p.is_dir()) == sorted([a.name, b.name])  # refusal wrote nothing
    with pytest.raises(scratch.CapExceeded, match="between 1 and the total cap"):
        scratch.lease("huge", cap=20_000, base=base, total=10_000)
    a.release()
    c = scratch.lease("c", cap=4000, base=base, total=10_000)
    assert c.path.is_dir() and b.path.is_dir()


def test_concurrent_processes_never_overbook_the_total(tmp_path):
    base = tmp_path / "scratch"
    code = ("try:\n"
            "    h = s.lease('race', cap=3000, total=10_000, ttl=60)\n"
            "    print('ok', h.name)\n"
            "except s.CapExceeded:\n"
            "    print('refused')\n")
    procs = [subprocess.Popen([sys.executable, "-c", _LOAD + code], stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "ANNOTATE_SCRATCH_ROOT": str(base)}) for _ in range(8)]
    results = [p.communicate(timeout=60)[0].split()[0] for p in procs]
    assert results.count("ok") == 3 and results.count("refused") == 5  # 3 x 3000 <= 10000 < 4 x 3000
    assert len(list(base.glob("*.lease.json"))) == 3


def test_unowned_bytes_count_against_the_total(tmp_path):
    base = tmp_path / "scratch"
    base.mkdir()
    (base / "left-by-hand").mkdir()
    (base / "left-by-hand" / "copy").write_bytes(b"x" * 5000)
    with pytest.raises(scratch.CapExceeded, match="5000 reserved or unowned"):
        scratch.lease("a", cap=6000, base=base, total=10_000)
    assert (base / "left-by-hand" / "copy").exists()  # counted, never deleted


def test_free_space_floor_refuses_admission(tmp_path):
    base = tmp_path / "scratch"
    with pytest.raises(scratch.CapExceeded, match="floor"):
        scratch.lease("a", cap=1000, base=base, total=10_000, min_free=10 ** 18)


def test_ttls_must_be_finite_and_positive(tmp_path):
    for ttl in (0, -1, float("nan"), float("inf")):
        with pytest.raises(scratch.ScratchError, match="ttl"):
            scratch.lease("a", cap=10, ttl=ttl, base=tmp_path / "scratch", total=100)


# --- leased -> released -> deleting ----------------------------------------------------------

def test_released_deleting_dead_and_expired_runs_are_reclaimed_but_live_and_unknown_are_not(tmp_path):
    base = tmp_path / "scratch"
    # Lease all five while live (each lease() reclaims), then age four of them.
    live, dead, expired, released, crashed = (scratch.lease(n, cap=100, pid=os.getpid(), base=base, total=10_000)
                                              for n in ("live", "dead", "old", "rel", "crash"))
    for held in (dead, expired, released, crashed):
        (held.path / "data").write_bytes(b"x" * 50)
    scratch._write(base, dead.name, {**_record(base, dead.name), "pid": _dead_pid()})
    scratch._write(base, expired.name, {**_record(base, expired.name), "pid": None, "expires_at": time.time() - 1})
    # A release interrupted after "released", and a delete interrupted mid-way.
    scratch._write(base, released.name, {**_record(base, released.name), "state": "released"})
    scratch._write(base, crashed.name, {**_record(base, crashed.name), "state": "deleting"})
    stray = base / "not-a-lease"
    stray.mkdir()
    (stray / "keep").write_text("someone else's")
    done = {d["name"]: d for d in scratch.reclaim(base)}
    assert set(done) == {dead.name, expired.name, released.name, crashed.name}
    assert done[crashed.name]["reason"] == "deleting" and done[released.name]["reason"] == "released"
    assert all(d["freed"] == 50 for d in done.values())
    assert live.path.is_dir() and _record(base, live.name)["state"] == "leased"
    assert (stray / "keep").read_text() == "someone else's"
    assert sorted(p.name for p in base.glob("*.lease.json")) == [f"{live.name}.lease.json"]


def test_a_killed_owner_is_reclaimed_by_the_next_lease(tmp_path):
    base = tmp_path / "scratch"
    proc = subprocess.Popen([sys.executable, "-c", _LOAD + "h = s.lease_for_process('bench', cap=1000, total=10_000)\n"
                             "(h.path / 'data').write_bytes(b'x' * 500)\nprint(h.path, flush=True)\ntime.sleep(60)\n"],
                            stdout=subprocess.PIPE, text=True, env={**os.environ, "ANNOTATE_SCRATCH_ROOT": str(base)})
    run = Path(proc.stdout.readline().strip())
    proc.kill()
    proc.wait()
    assert run.is_dir()  # SIGKILL skips atexit
    scratch.lease("next", cap=1000, base=base, total=10_000)
    assert not run.exists() and not (base / f"{run.name}.lease.json").exists()


def test_read_only_copied_directories_are_still_deleted(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=1, each=10)
    (source / "sub").mkdir()
    (source / "sub" / "f").write_text("x")
    (source / "sub").chmod(0o500)
    try:
        held = scratch.lease("ro", cap=1000, base=base, total=10_000)
        held.copytree(source)
        assert held.release() == 11 and not held.path.exists()
    finally:
        (source / "sub").chmod(0o700)


def test_state_changes_wait_for_the_root_lock(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("x", cap=100, base=base, total=10_000)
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
    victims = {"keep-0000beef": "{torn", "list-0000beef": "[]", "bare-0000beef": '{"state":"leased"}'}
    for name, text in victims.items():
        (base / name).mkdir()
        (base / name / "data").write_text("precious")
        (base / f"{name}.lease.json").write_text(text)
    outside = _page(tmp_path / "outside", files=1, each=10)
    (tmp_path / "forged.json").write_text(json.dumps({"state": "released", "cap": 10}))
    (base / "evil-0000beef.lease.json").symlink_to(tmp_path / "forged.json")
    (base / "evil-0000beef").symlink_to(outside)
    (base / ".lease.json").write_text(json.dumps({"state": "released", "cap": 10}))
    assert scratch.reclaim(base) == []
    for name in victims:
        assert (base / name / "data").read_text() == "precious"
    assert len(list(outside.iterdir())) == 1 and base.is_dir()
    assert len(scratch.status(base)["suspect_records"]) == 5


def test_a_symlinked_root_is_refused(tmp_path):
    target = _page(tmp_path / "elsewhere", files=1, each=10)
    (tmp_path / "scratch").symlink_to(target)
    with pytest.raises(scratch.ScratchError, match="not a symlink"):
        scratch.lease("a", cap=10, base=tmp_path / "scratch", total=100)
    assert sorted(p.name for p in target.iterdir()) == ["f0.bin"]


def test_cli_release_refuses_paths_that_are_not_runs(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    live = scratch.lease("live", cap=10, base=base, total=100)
    (base / "alias-0000beef").symlink_to(live.path)
    for bad in (tmp_path / "outside", base / "alias-0000beef", base / ".." / "scratch", base):
        assert scratch.main(["release", str(bad)]) == 2
    assert live.path.is_dir()


def test_tools_that_take_a_destination_need_a_live_lease(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    live = scratch.lease("rehearsal", cap=500, pid=os.getpid(), base=base, total=10_000)
    assert scratch.held(live.path).cap == 500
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
    assert scratch.main(["lease", "perf", "--cap", "1k", "--copy", str(source)]) == 0
    run = Path(capsys.readouterr().out.strip())
    assert sorted(p.name for p in (run / "page").iterdir()) == ["f0.bin", "f1.bin"]
    assert _record(base, run.name)["expires_at"] > time.time()
    assert scratch.main(["lease", "big", "--cap", "1k", "--copy", str(_page(tmp_path / "big", 3, 400))]) == 2
    assert [r["name"] for r in scratch.status(base)["runs"]] == [run.name]  # the refused copy left nothing
    capsys.readouterr()
    assert scratch.main(["release", str(run)]) == 0 and not run.exists()


def test_release_process_leases_frees_each_fixture_in_turn(tmp_path):
    base = tmp_path / "scratch"
    proc = _python("for n in range(5):\n"
                   "    s.lease_for_process('fixture', cap=4000, total=10_000)\n"
                   "    s.release_process_leases()\n"
                   "print('done')\n", base)
    assert proc.stdout.strip() == "done", proc.stderr


def test_opt_in_contract_matches_the_code():
    text = (Path(__file__).resolve().parents[1] / "opt-in-contract.yaml").read_text()
    for key in ("managed_paths", "retention_budget", "cost_budget", "admission_lane", "merge_route",
                "release_authority", "recovery_owner"):
        assert re.search(rf"^{key}:", text, re.M), key
    assert "root_darwin: /private/tmp/agent-annotate-scratch" in text and "root_linux: /tmp/agent-annotate-scratch" in text
    assert str(scratch.DEFAULT_ROOT) in text
    for field, value in (("per_run_cap_bytes", scratch.DEFAULT_RUN_CAP), ("total_cap_bytes", scratch.DEFAULT_TOTAL_CAP),
                         ("free_space_floor_bytes", scratch.DEFAULT_FLOOR), ("shell_lease_ttl_seconds", scratch.DEFAULT_TTL),
                         ("process_lease_ttl_seconds", scratch.PROCESS_TTL)):
        assert f"{field}: {value}" in text, field
    # A '#' after a space starts a YAML comment; every value that holds one must be quoted.
    for line in text.splitlines():
        value = line.split(":", 1)[1] if ":" in line and not line.lstrip().startswith("#") else ""
        unquoted = value.split(" #", 1)[0].strip()
        assert "#" not in unquoted or unquoted.startswith(("'", '"')), line
