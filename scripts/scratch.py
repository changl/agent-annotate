"""Capped scratch space for page copies (benches, perf runs, reviews).

Why: hand-made copies of a 3.4 GB page under /private/tmp/polldelta reached
97 GiB and filled the M1 Max. Every copy now goes through a lease here:

- one root (ANNOTATE_SCRATCH_ROOT, default /private/tmp/agent-annotate-scratch):
  a real directory owned by this user, never a symlink. Its total cap and
  free-space floor are saved in <root>/.policy.json the first time it is used;
  a later caller asking for different values is refused.
- a per-run cap: copies through Lease.copytree/copyfile are bounded as they
  are written (bytes rounded up to whole 4 KiB blocks), so a copy never puts
  more than the cap in a run. Writes a run makes later are checked by the
  process watchdog every 2 s and at every admission, and a run over its cap is
  deleted. That later check is periodic: macOS gives an unprivileged user no
  per-directory quota.
- a total cap: a lease is admitted only if, for every leased run, the larger of
  its cap and its measured size, plus every other byte in the root, plus its
  own cap fit the total.
- a free-space floor (40 GiB): a lease is refused if the volume could fall below
  it once every leased run reaches its cap.
- states leased -> released -> deleting -> gone, every change under <root>/.lock;
  deleters also take the run's copy lock, so nothing is deleted under a copy.
  Releasing deletes at once. A run whose owner process is gone (pid dead, or
  reused by another process), whose ttl passed, or whose delete was cut short is
  finished by the next lease or reclaim. Only a run dir whose inode matches its
  valid lease record is deleted: nothing outside the root, nothing without a
  record, and nothing that replaced a run. Malformed records are reported and
  their bytes still count against the total.

Threat model: cooperating agents and scripts run by this one user. It bounds
mistakes (forgotten copies, crashed runs, oversized pages), not a hostile
process of the same user, which could delete anything anyway.

Shell use (an agent that needs a copy), from any checkout:
    python3 scripts/scratch.py lease perf --copy <page dir>   # prints the run dir
    python3 scripts/scratch.py release <run dir>
    python3 scripts/scratch.py status
It lives in scripts/, not the package, so benches measuring an older revision
(PYTHONPATH=<old>/src) still get the caps. Standard library only.
"""
from __future__ import annotations

import argparse
import atexit
import fcntl
import json
import math
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

GIB = 1024 ** 3
BLOCK = 4096
DEFAULT_ROOT = Path("/private/tmp/agent-annotate-scratch" if sys.platform == "darwin" else "/tmp/agent-annotate-scratch")
DEFAULT_RUN_CAP = 5 * GIB     # one FLD page copy (3.4 GB) plus server growth
HEADROOM = 1 * GIB            # charged per run on top of its cap, for writes between watchdog checks
DEFAULT_TOTAL_CAP = 20 * GIB  # three runs of cap + headroom
DEFAULT_FLOOR = 40 * GIB      # the M1 Max's free-space floor
DEFAULT_TTL = 4 * 3600        # shell leases have no live owner pid
PROCESS_TTL = 24 * 3600       # last resort if the owner check cannot tell
INTERVAL = 2.0                # watchdog check, seconds; one check walks a 13k-file FLD copy in ~0.1 s CPU
GRACE = 2.0                   # seconds between SIGINT and SIGKILL
STATES = ("leased", "released", "deleting")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*-[0-9a-f]{8}")
_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._ -]*")
_MAX_RECORD = 64 * 1024


class ScratchError(RuntimeError):
    pass


class CapExceeded(ScratchError):
    pass


def _abs(path: Path | str) -> Path:
    return Path(os.path.normpath(os.path.abspath(path)))


def root() -> Path:
    return _abs(os.environ.get("ANNOTATE_SCRATCH_ROOT") or DEFAULT_ROOT)


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    return default if value is None or value == "" else int(value)


def _blocks(n: int) -> int:
    return -(-n // BLOCK) * BLOCK


def _entry_bytes(info: os.stat_result) -> int:
    # Allocation where the filesystem reports it (sparse files, clones), length otherwise.
    return max(info.st_size if not stat.S_ISDIR(info.st_mode) else 0, getattr(info, "st_blocks", 0) * 512)


def size(path: Path) -> int:
    """Bytes under path, symlinks not followed; an upper bound for APFS clones."""
    try:
        total = _entry_bytes(os.lstat(path))
    except FileNotFoundError:
        return 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for entry in entries:
                    try:
                        total += _entry_bytes(entry.stat(follow_symlinks=False))
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                    except FileNotFoundError:
                        pass
        except (FileNotFoundError, NotADirectoryError):
            pass
    return total


def _check_root(base: Path) -> None:
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = os.lstat(base)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ScratchError(f"{base} must be a real directory owned by this user, not a symlink")


@contextmanager
def _flock(path: Path, blocking: bool = True):
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


@contextmanager
def _locked(base: Path):
    _check_root(base)
    with _flock(base / ".lock"):
        yield


def _write(base: Path, name: str, record: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=base, prefix=".rec-")  # O_EXCL: never through a planted symlink
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(record))
        os.replace(tmp, base / name)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read_json(path: Path):
    """A small regular file's JSON, or None. Never follows a symlink or blocks on a FIFO."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_RECORD:
            return None
        try:
            return json.loads(fh.read(_MAX_RECORD))
        except ValueError:
            return None


def _policy(base: Path, total: int | None, min_free: int | None, headroom: int | None) -> tuple[int, int, int]:
    """The root's saved (total cap, floor, per-run headroom), written on first use. Caller holds the lock."""
    asked = {"total_cap": _env_int("ANNOTATE_SCRATCH_TOTAL_CAP", DEFAULT_TOTAL_CAP) if total is None else total,
             "floor": _env_int("ANNOTATE_SCRATCH_FLOOR", DEFAULT_FLOOR) if min_free is None else min_free,
             "headroom": _env_int("ANNOTATE_SCRATCH_HEADROOM", HEADROOM) if headroom is None else headroom}
    saved = _read_json(base / ".policy.json")
    if not (isinstance(saved, dict) and all(type(saved.get(k)) is int and saved[k] >= 0 for k in asked)):
        if (base / ".policy.json").exists() or os.path.islink(base / ".policy.json"):
            raise ScratchError(f"{base}/.policy.json is unreadable; fix or remove it while no runs are leased")
        _write(base, ".policy.json", asked)
        saved = asked
    if asked != {k: saved[k] for k in asked}:
        raise ScratchError(f"{base} keeps {json.dumps(saved, sort_keys=True)}; asked {json.dumps(asked, sort_keys=True)}. "
                           "Change .policy.json only while no runs are leased")
    return saved["total_cap"], saved["floor"], saved["headroom"]


def _processes() -> dict[int, tuple[int, str]]:
    """pid -> (ppid, start time) for every process, from one ps call."""
    try:
        with subprocess.Popen(["ps", "-A", "-o", "pid=,ppid=,lstart="], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as ps:
            stdout = ps.communicate(timeout=10)[0]
    except (OSError, subprocess.SubprocessError):
        return {}
    table = {}
    for line in stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and int(parts[0]) != ps.pid:
            table[int(parts[0])] = (int(parts[1]), parts[2].strip())
    return table


def _start(pid: int) -> str | None:
    """The process's start time, to tell a reused pid from the owner."""
    return _processes().get(pid, (0, None))[1]


def _descendants(pid: int, table: dict[int, tuple[int, str]]) -> list[list]:
    """[pid, start] of every process below pid."""
    children: dict[int, list[int]] = {}
    for child, (parent, _) in table.items():
        children.setdefault(parent, []).append(child)
    out, stack = [], list(children.get(pid, []))
    while stack:
        child = stack.pop()
        out.append([child, table[child][1]])
        stack.extend(children.get(child, []))
    return sorted(out)


def _alive(pid: int, start: str | None) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return start is None or _start(pid) in (None, start)


def _stop(procs: list[list], grace: float = GRACE) -> bool:
    """SIGINT, then SIGKILL after grace, each process still the one recorded; True once all are gone."""
    procs = [p for p in procs if p[0] != os.getpid() and _alive(*p)]
    for sig in (signal.SIGINT, signal.SIGKILL):
        for pid, _ in procs:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            procs = [p for p in procs if _alive(*p)]
            if not procs:
                return True
            time.sleep(0.05)
    return not [p for p in procs if _alive(*p)]


def _finite(value) -> bool:
    return value is None or (type(value) in (int, float) and math.isfinite(value))


def _proc(value) -> bool:
    return (isinstance(value, list) and len(value) == 2 and type(value[0]) is int and 0 < value[0] < 2 ** 31
            and isinstance(value[1], str))


def _valid(name: str, record) -> bool:
    return (isinstance(record, dict) and _NAME.fullmatch(name) is not None
            and record.get("state") in STATES
            and type(record.get("cap")) is int and record["cap"] > 0
            and (record.get("pid") is None or (type(record["pid"]) is int and 0 < record["pid"] < 2 ** 31))
            and (record.get("pid_start") is None or isinstance(record["pid_start"], str))
            and isinstance(record.get("writers", []), list) and all(map(_proc, record.get("writers", [])))
            and _finite(record.get("expires_at"))
            and type(record.get("ino")) is int and type(record.get("dev")) is int)


def _writers(record: dict) -> list[list]:
    """The owner and every child process it recorded."""
    owner = [[record["pid"], record.get("pid_start")]] if record.get("pid") else []
    return owner + record.get("writers", [])


def _records(base: Path) -> tuple[dict[str, dict], list[str]]:
    """Valid lease records by run name, and the names of records that are not valid (never acted on)."""
    good, suspect = {}, []
    for path in base.glob("*.lease.json"):
        name = path.name[: -len(".lease.json")]
        record = _read_json(path)
        if _valid(name, record):
            good[name] = record
        else:
            suspect.append(path.name)
    return good, sorted(suspect)


def _live(record: dict, now: float) -> bool:
    if record["state"] != "leased":
        return False
    if record.get("expires_at") is not None and record["expires_at"] < now:
        return False
    # A process lease stays live while its owner or any child it recorded still runs.
    return record.get("pid") is None or any(_alive(*p) for p in _writers(record))


def _rmtree(path: Path) -> None:
    def retry(func, target, _exc):  # copied pages can hold read-only or Finder-locked entries
        for item in (os.path.dirname(target), target):
            if hasattr(os, "chflags"):
                try:
                    os.chflags(item, 0, follow_symlinks=False)
                except OSError:
                    pass
            if os.path.isdir(item) and not os.path.islink(item):
                os.chmod(item, 0o700)
        func(target)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=retry)
    else:
        shutil.rmtree(path, onerror=retry)


def _delete(base: Path, name: str, record: dict, *, wait: bool = False) -> int:
    """-> deleting -> gone, holding the run's copy lock. Caller holds the root lock.

    Every recorded writer (owner and children, never this process) is stopped first.
    Raises OSError (the record is kept, the next reclaim retries) if a writer will not exit,
    a copy is running, or what sits at the run's path is not the directory the lease created.
    """
    run = base / name
    if not _stop(_writers(record)):
        raise OSError(f"{run}: a writer did not exit; left in place")
    with _flock(base / f".{name}.copy", blocking=wait):
        if record["state"] != "deleting":
            try:
                _write(base, f"{name}.lease.json", {**record, "state": "deleting"})
            except OSError:
                pass  # a full disk must not block the delete that frees it; the old record still authorizes it
        try:
            info = os.lstat(run)
        except FileNotFoundError:
            info = None
        freed = 0
        if info is not None and stat.S_ISLNK(info.st_mode):
            run.unlink()  # removes only the link
        elif info is not None:
            if not stat.S_ISDIR(info.st_mode) or (info.st_ino, info.st_dev) != (record["ino"], record["dev"]):
                raise OSError(f"{run} is not the directory this lease created; left in place")
            freed = size(run)
            _rmtree(run)
        (base / f"{name}.lease.json").unlink(missing_ok=True)
    (base / f".{name}.copy").unlink(missing_ok=True)
    return freed


def _reclaim_locked(base: Path) -> list[dict]:
    """Delete released, deleting, dead, expired and over-cap runs. Caller holds the lock."""
    now, done = time.time(), []
    for name, record in _records(base)[0].items():
        if _live(record, now):
            used = size(base / name)
            if used <= record["cap"]:
                continue
            reason = f"over its cap ({used} > {record['cap']} bytes)"
        else:
            reason = record["state"] if record["state"] != "leased" else "owner gone or ttl passed"
        try:
            done.append({"name": name, "reason": reason, "freed": _delete(base, name, record)})
        except OSError as exc:  # kept; counted at its measured size; retried next time
            done.append({"name": name, "reason": reason, "freed": 0, "error": str(exc)})
    return done


def reclaim(base: Path | None = None) -> list[dict]:
    base = base or root()
    with _locked(base):
        return _reclaim_locked(base)


def _check_dest(dest: str) -> Path:
    parts = Path(dest).parts
    if not parts or any(not _PART.fullmatch(p) or p in (".", "..") for p in parts):
        raise ScratchError(f"copy destination must be plain names inside the run, not {dest!r}")
    return Path(*parts)


class Lease:
    def __init__(self, base: Path, name: str, cap: int):
        self.base, self.name, self.cap = base, name, cap

    @property
    def path(self) -> Path:
        return self.base / self.name

    def used(self) -> int:
        return size(self.path)

    def check(self) -> int:
        used = self.used()
        if used > self.cap:
            raise CapExceeded(f"{self.path}: {used} bytes is over the {self.cap}-byte run cap")
        return used

    @contextmanager
    def _writing(self):
        """The run's copy lock (deleters take it too) and the budget left, in whole blocks."""
        with _flock(self.base / f".{self.name}.copy"):
            if not _valid(self.name, _read_json(self.base / f"{self.name}.lease.json")) or not self.path.is_dir():
                raise ScratchError(f"{self.path} is no longer leased")
            yield [self.cap - self.used()]

    def _copy_file(self, src, dst, budget: list[int], label) -> str:
        fd = os.open(src, os.O_RDONLY | os.O_NONBLOCK)  # a FIFO opens without blocking, then is refused
        with os.fdopen(fd, "rb") as fin:
            if not stat.S_ISREG(os.fstat(fin.fileno()).st_mode):
                raise ScratchError(f"{src} is not a regular file")
            os.set_blocking(fd, True)
            if os.path.lexists(dst):  # a re-run replaces its own earlier copy (dst is always inside the run)
                os.unlink(dst)
            self._charge(budget, BLOCK, label)  # the entry itself, so a tree of empty files is not free
            with open(dst, "xb") as fout:
                while chunk := fin.read(1 << 20):
                    self._charge(budget, _blocks(len(chunk)), label)
                    fout.write(chunk)
        shutil.copymode(src, dst)  # not copystat: no Finder-lock flags that would block the delete
        return dst

    def copytree(self, source: Path | str, dest: str = "page", **kwargs) -> Path:
        """shutil.copytree into <run>/<dest>, bounded as it writes: it stops before the block that would pass the cap."""
        target = self.path / _check_dest(dest)
        ignore = kwargs.pop("ignore", None)
        with self._writing() as budget:
            def charge_dir(src, names):  # called once per directory, before copytree creates it
                self._charge(budget, BLOCK, source)
                return ignore(src, names) if ignore else set()
            for _ in self._missing_parents(target):
                self._charge(budget, BLOCK, source)
            # CapExceeded is not an OSError, so copytree stops at once instead of collecting it.
            shutil.copytree(source, target, ignore=charge_dir,
                            copy_function=lambda s, d: self._copy_file(s, d, budget, source), **kwargs)
        return target

    def copyfile(self, source: Path | str, dest: str) -> Path:
        target = self.path / _check_dest(dest)
        with self._writing() as budget:
            for _ in self._missing_parents(target):
                self._charge(budget, BLOCK, source)
            target.parent.mkdir(parents=True, exist_ok=True)
            self._copy_file(source, target, budget, source)
        return target

    def _missing_parents(self, target: Path) -> list[Path]:
        return [p for p in target.parents if p.is_relative_to(self.path) and p != self.path and not p.exists()]

    def _charge(self, budget: list[int], n: int, label) -> None:
        if n > budget[0]:
            raise CapExceeded(f"copying {label} into {self.path} would pass the {self.cap}-byte run cap")
        budget[0] -= n

    def release(self) -> int:
        """leased -> released -> deleting -> gone, under the lock; waits for a running copy. Returns bytes freed."""
        with _locked(self.base):
            record = _records(self.base)[0].get(self.name)
            if record is None:
                return 0
            record = {**record, "state": "released"}
            try:
                _write(self.base, f"{self.name}.lease.json", record)
            except OSError:
                pass  # full disk: go straight to the delete
            return _delete(self.base, self.name, record, wait=True)


def lease(label: str, cap: int = DEFAULT_RUN_CAP, *, pid: int | None = None, ttl: float | None = None,
          base: Path | None = None, total: int | None = None, min_free: int | None = None,
          headroom: int | None = None) -> Lease:
    """Admit a run if it fits the root's total cap and keeps the volume above its floor."""
    base = _abs(base) if base else root()
    if ttl is not None and not (type(ttl) in (int, float) and math.isfinite(ttl) and ttl > 0):
        raise ScratchError(f"ttl must be a finite number of seconds above 0, not {ttl}")
    slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:40] or "run"
    with _locked(base):
        total, min_free, headroom = _policy(base, total, min_free, headroom)
        if type(cap) is not int or cap <= 0 or cap + headroom > total:
            raise CapExceeded(f"run cap {cap} plus headroom {headroom} must be between 1 and the total cap {total}")
        _reclaim_locked(base)
        records, _ = _records(base)
        runs = {n: size(base / n) for n in records}
        # Each surviving run is charged its cap plus headroom, or its size if larger; every other byte in the root too.
        other = max(size(base) - sum(runs.values()), 0)
        reserved = sum(max(r["cap"] + headroom, runs[n]) for n, r in records.items()) + other
        if reserved + cap + headroom > total:
            raise CapExceeded(f"scratch total cap {total} bytes: {reserved} reserved or in use, "
                              f"{cap} + {headroom} headroom asked")
        growth = sum(max(r["cap"] + headroom - runs[n], 0) for n, r in records.items()) + cap + headroom
        free = shutil.disk_usage(base).free
        if free - growth < min_free:
            raise CapExceeded(f"{free} bytes free; {growth} more could be written, leaving less than the "
                              f"{min_free}-byte floor")
        while True:
            name = f"{slug}-{secrets.token_hex(4)}"
            if not os.path.lexists(base / f"{name}.lease.json"):
                try:
                    (base / name).mkdir(mode=0o700)
                    break
                except FileExistsError:
                    pass
        info = os.lstat(base / name)
        now = time.time()
        # A crash between mkdir and here leaves an empty, unrecorded dir: counted, never deleted.
        _write(base, f"{name}.lease.json", {
            "state": "leased", "cap": cap, "pid": pid, "pid_start": _start(pid) if pid else None, "label": label,
            "created_at": now, "expires_at": now + ttl if ttl else None, "ino": info.st_ino, "dev": info.st_dev})
    return Lease(base, name, cap)


def held(run: Path | str) -> Lease:
    """The live lease whose run dir is `run`; for tools that take a destination from the caller."""
    base, run = root(), _abs(run)
    records = _records(base)[0] if run.parent == base and base.is_dir() and not run.is_symlink() else {}
    record = records.get(run.name)
    if not record or not _live(record, time.time()):
        raise ScratchError(f"{run} is not a live scratch run; lease one: python3 scripts/scratch.py lease <label>")
    return Lease(base, run.name, record["cap"])


_PROCESS_LEASES: list[Lease] = []


def _record_writers(held_lease: Lease, writers: list[list]) -> None:
    with _locked(held_lease.base):
        path = held_lease.base / f"{held_lease.name}.lease.json"
        record = _read_json(path)
        if _valid(held_lease.name, record) and record["state"] == "leased":
            _write(held_lease.base, path.name, {**record, "writers": writers})


def lease_for_process(label: str, cap: int = DEFAULT_RUN_CAP, *, interval: float = INTERVAL, grace: float = GRACE,
                      **kwargs) -> Lease:
    """A lease tied to this process and every child it starts.

    A watchdog runs every `interval` seconds. It records this process's children (pid and start
    time) in the lease, so a lease stays live while any of them runs and a delete stops them
    first. On a cap breach it sends SIGINT to the children and to this process (KeyboardInterrupt
    in the main thread), then SIGKILL to whatever is still running `grace` seconds later. At exit
    the children are stopped, then the run is released. If the process is killed, the next lease
    stops any recorded child that is still running and deletes the run.
    """
    kwargs.setdefault("ttl", PROCESS_TTL)
    held_lease = lease(label, cap, pid=os.getpid(), **kwargs)
    _PROCESS_LEASES.append(held_lease)

    def finish():
        _stop(_descendants(os.getpid(), _processes()), grace)
        held_lease.release()

    atexit.register(finish)
    watch(held_lease, interval, grace)
    return held_lease


def watch(held_lease: Lease, interval: float = INTERVAL, grace: float = GRACE) -> None:
    """Start the cap watchdog for a lease this process writes into (see lease_for_process)."""

    def run():
        record, known = held_lease.base / f"{held_lease.name}.lease.json", []
        while record.exists():
            kids = _descendants(os.getpid(), _processes())
            if kids != known:
                known = kids
                _record_writers(held_lease, kids)
            if held_lease.used() > held_lease.cap:
                print(f"scratch: {held_lease.path} passed its {held_lease.cap}-byte cap; stopping", file=sys.stderr)
                for pid, _ in kids:
                    try:
                        os.kill(pid, signal.SIGINT)
                    except ProcessLookupError:
                        pass
                os.kill(os.getpid(), signal.SIGINT)  # a real signal wakes a blocked main; interrupt_main() does not
                time.sleep(grace)
                for pid, start in _descendants(os.getpid(), _processes()):
                    if _alive(pid, start):
                        os.kill(pid, signal.SIGKILL)
                os.kill(os.getpid(), signal.SIGKILL)  # SIGINT was ignored or caught; the next lease deletes the run
            time.sleep(interval)

    threading.Thread(target=run, daemon=True, name="scratch-cap").start()


def release_process_leases() -> int:
    """Release every lease this process took; for scripts that copy several pages in turn."""
    freed = 0
    while _PROCESS_LEASES:
        freed += _PROCESS_LEASES.pop().release()
    return freed


def copy_page(source: Path | str, label: str, cap: int = DEFAULT_RUN_CAP, **copytree_kwargs) -> Path:
    """The bench scripts' page copy: a process lease plus a capped copytree into it."""
    return lease_for_process(label, cap).copytree(source, "page", **copytree_kwargs)


def status(base: Path | None = None) -> dict:
    base = _abs(base) if base else root()
    if not base.is_dir():
        return {"root": str(base), "used": 0, "runs": [], "suspect_records": []}
    with _locked(base):
        now = time.time()
        records, suspect = _records(base)
        runs = [{"name": n, **r, "live": _live(r, now), "used": size(base / n)} for n, r in records.items()]
        return {"root": str(base), "policy": _read_json(base / ".policy.json"), "used": size(base), "runs": runs,
                "suspect_records": suspect}


def _bytes(text: str) -> int:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmgt]?)i?b?", text.strip().lower())
    if not match:
        raise argparse.ArgumentTypeError(f"not a size: {text}")
    return int(float(match[1]) * 1024 ** " kmgt".index(match[2] or " "))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts/scratch.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("lease", help="lease a run dir and print it")
    p.add_argument("label")
    p.add_argument("--cap", type=_bytes, default=DEFAULT_RUN_CAP, help="run cap, e.g. 6G")
    p.add_argument("--ttl", type=float, default=DEFAULT_TTL, help="seconds until reclaimable")
    p.add_argument("--copy", type=Path, help="page dir to copy into <run>/page")
    p = sub.add_parser("release", help="release and delete a run dir")
    p.add_argument("run", type=Path)
    sub.add_parser("reclaim", help="delete released, dead, expired and over-cap runs")
    sub.add_parser("status", help="print usage as JSON")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "lease":
            run = lease(args.label, args.cap, ttl=args.ttl)
            if args.copy:
                try:
                    run.copytree(args.copy, "page", ignore=shutil.ignore_patterns("*.lock", "*.log"))
                except BaseException:
                    run.release()
                    raise
            print(run.path)
        elif args.cmd == "release":
            run, base = _abs(args.run), root()
            if run.parent != base or run.is_symlink() or not _NAME.fullmatch(run.name):
                raise ScratchError(f"{run} is not a run under {base}")
            print(json.dumps({"freed": Lease(base, run.name, 1).release()}))
        elif args.cmd == "reclaim":
            print(json.dumps(reclaim()))
        else:
            print(json.dumps(status(), indent=2))
    except ScratchError as exc:
        print(f"scratch: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
