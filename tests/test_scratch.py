"""scripts/scratch.py: the per-run cap, the total cap and leased -> released -> deleting cleanup."""

import importlib.util
import json
import os
import re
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


def test_per_run_cap_stops_the_copy_before_the_breaking_file_and_release_reclaims(tmp_path):
    base = tmp_path / "scratch"
    source = _page(tmp_path / "src", files=5, each=300)  # 1500 bytes
    held = scratch.lease("perf", cap=1000, base=base, total=10_000)
    with pytest.raises(scratch.CapExceeded, match="run cap"):
        held.copytree(source)
    assert held.used() <= 1000  # 3 files copied, the 4th refused before any byte of it was written
    assert held.release() == held.cap - 100 and not held.path.exists()
    assert list(base.glob("*.lease.json")) == []
    fits = scratch.lease("perf", cap=2000, base=base, total=10_000)
    assert scratch.size(fits.copytree(source)) == 1500 and fits.check() == 1500


def test_a_run_that_grows_past_its_cap_is_revoked_by_the_next_admission(tmp_path):
    base = tmp_path / "scratch"
    held = scratch.lease("grow", cap=1000, pid=os.getpid(), base=base, total=10_000)
    (held.path / "wal").write_bytes(b"x" * 1500)
    with pytest.raises(scratch.CapExceeded):
        held.check()
    other = scratch.lease("next", cap=1000, base=base, total=10_000)
    assert not held.path.exists() and not (base / f"{held.name}.lease.json").exists()
    assert other.path.is_dir()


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
    # The guarantee: live runs can never jointly hold more than the total.
    assert sum(r["cap"] for r in map(json.loads, (p.read_text() for p in base.glob("*.lease.json")))) <= 10_000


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
    time.sleep(0.05)
    done = {d["name"]: d for d in scratch.reclaim(base)}
    assert set(done) == {dead.name, expired.name, released.name, crashed.name}
    assert done[crashed.name]["reason"] == "deleting" and done[released.name]["reason"] == "released"
    assert all(d["freed"] == 50 for d in done.values())
    assert live.path.is_dir() and _record(base, live.name)["state"] == "leased"
    assert (stray / "keep").read_text() == "someone else's"
    assert sorted(p.name for p in base.glob("*.lease.json")) == [f"{live.name}.lease.json"]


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


def test_cleanup_never_leaves_the_root(tmp_path):
    base = tmp_path / "scratch"
    base.mkdir()
    outside = _page(tmp_path / "outside", files=2, each=10)
    (base / "evil").symlink_to(outside)
    scratch._write(base, "evil", {"state": "released", "cap": 10})
    (base / ".lease.json").write_text(json.dumps({"state": "released", "cap": 10}))  # names the root itself
    scratch.reclaim(base)
    assert not (base / "evil").exists() and len(list(outside.iterdir())) == 2
    assert base.is_dir()
    assert scratch.main(["release", str(outside)]) == 2  # the CLI refuses a path that is not a run


def test_process_lease_watchdog_stops_an_over_cap_run_and_exit_deletes_it(tmp_path):
    base = tmp_path / "scratch"
    code = (
        "import sys, time, importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('s', {str(_SCRIPTS / 'scratch.py')!r})\n"
        "s = importlib.util.module_from_spec(spec); spec.loader.exec_module(s)\n"
        "held = s.lease_for_process('bench', cap=1000, interval=0.05, total=10_000)\n"
        "print(held.path, flush=True)\n"
        "(held.path / 'grow').write_bytes(b'x' * 2000)\n"
        "time.sleep(30)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20,
                          env={**os.environ, "ANNOTATE_SCRATCH_ROOT": str(base)})
    assert proc.returncode != 0 and "KeyboardInterrupt" in proc.stderr and "passed its 1000-byte cap" in proc.stderr
    run = Path(proc.stdout.strip())
    assert run.parent == base and not run.exists() and list(base.glob("*.lease.json")) == []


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


def test_tools_that_take_a_destination_need_a_live_lease(tmp_path, monkeypatch):
    base = tmp_path / "scratch"
    monkeypatch.setenv("ANNOTATE_SCRATCH_ROOT", str(base))
    live = scratch.lease("rehearsal", cap=500, pid=os.getpid(), base=base, total=10_000)
    assert scratch.held(live.path).cap == 500
    for bad in (tmp_path / "anywhere", base, base / "missing"):
        with pytest.raises(scratch.ScratchError, match="not a live scratch run"):
            scratch.held(bad)
    live.release()
    with pytest.raises(scratch.ScratchError):
        scratch.held(live.path)


def test_opt_in_contract_names_the_scratch_root_and_caps():
    text = (Path(__file__).resolve().parents[1] / "opt-in-contract.yaml").read_text()
    for key in ("managed_paths", "retention_budget", "cost_budget", "admission_lane", "merge_route",
                "release_authority", "recovery_owner"):
        assert re.search(rf"^{key}:", text, re.M), key
    assert str(scratch.DEFAULT_ROOT) in text
    assert f"per_run_cap_bytes: {scratch.DEFAULT_RUN_CAP}" in text
    assert f"total_cap_bytes: {scratch.DEFAULT_TOTAL_CAP}" in text
