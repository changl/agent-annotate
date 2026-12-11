"""Capped scratch space for page copies (benches, perf runs, reviews).

Why: hand-made copies of a 3.4 GB page under /private/tmp/polldelta reached
97 GiB and filled the M1 Max. Every copy now goes through a lease here:

- one root (ANNOTATE_SCRATCH_ROOT, default /private/tmp/agent-annotate-scratch):
  a real directory owned by this user, never a symlink. Its total cap, free-space
  floor and per-run headroom are validated and saved in <root>/.policy.json the
  first time it is used; a later caller asking for other values is refused.
- a per-run cap: Lease.copytree/copyfile write through directory descriptors
  (no destination symlink is ever followed) and are bounded as they write, so a
  copy never puts more than the cap in a run. Writes a run makes later are
  checked every 2 s by the watchdog and at every admission; a run over its cap
  is stopped (its whole process group: SIGINT, then SIGKILL after 2 s) and
  deleted. That later check is periodic (the Checker's option A: macOS gives an
  unprivileged user no per-directory quota), so each run also reserves headroom
  sized for writers up to MAX_WRITE_RATE over the detection window.
- a total cap: a lease is admitted only if, for every leased run, the larger of
  its cap plus headroom and its measured size, plus every byte in the root that
  no lease owns, plus its own cap, headroom and record fit the total.
- a free-space floor (40 GiB): a lease is refused if the volume could fall below
  it once every leased run reaches its cap plus headroom.
- states leased -> released -> deleting -> gone, every change under <root>/.lock;
  deleters also take the run's copy lock, so nothing is deleted under a copy.
  A process lease owns a process group: the lease stays live while any member
  runs, and a delete stops every member first. Releasing deletes at once. A run
  whose group is gone, whose ttl passed, or whose delete was cut short is
  finished by the next lease or reclaim. Only a run dir whose type, device and
  inode match its valid lease record is deleted: nothing outside the root,
  nothing without a record, nothing that replaced a run. Malformed records are
  reported, never acted on, and their bytes count against the total.

Threat model: cooperating agents and scripts run by this one user. It bounds
mistakes (forgotten copies, crashed runs, oversized pages), not a hostile
process of the same user, which could delete anything anyway. Writers that
leave their process group on purpose (setsid, start_new_session) are not
contained.

Shell use (an agent that needs a copy), from any checkout:
    python3 scripts/scratch.py lease perf --copy <page dir>   # prints the run dir
    python3 scripts/scratch.py release <run dir>
    python3 scripts/scratch.py status
A shell lease has no watchdog: it is held until its ttl (default 4 h) or release
and is checked against its cap at every admission. A tool that writes into it
for a while must attach() first (store_rehearsal.py does).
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
MIB = 1024 ** 2
BLOCK = 4096
DEFAULT_ROOT = Path("/private/tmp/agent-annotate-scratch" if sys.platform == "darwin" else "/tmp/agent-annotate-scratch")
DEFAULT_RUN_CAP = 4608 * MIB  # 4.5 GiB: one FLD page copy (3.4 GiB) plus server growth
INTERVAL = 2.0                # watchdog check, seconds; one check walks a 13k-file FLD copy in ~0.1 s CPU
SCAN_BUDGET = 0.25            # seconds one check may take
GRACE = 2.0                   # seconds between SIGINT and SIGKILL
MAX_WRITE_RATE = 400 * MIB    # supported writer throughput, bytes/s; page servers write far less
HEADROOM = 2 * GIB            # >= MAX_WRITE_RATE * (INTERVAL + SCAN_BUDGET + GRACE) = 1.66 GiB
DEFAULT_TOTAL_CAP = 20 * GIB  # three runs of cap + headroom (19.5 GiB)
DEFAULT_FLOOR = 40 * GIB      # the M1 Max's free-space floor
DEFAULT_TTL = 4 * 3600        # shell leases have no owner process
PROCESS_TTL = 24 * 3600       # last resort if the owner check cannot tell
STATES = ("leased", "released", "deleting")
COPY_OPTIONS = ("ignore", "dirs_exist_ok")  # anything else (symlinks=True, copy_function) would skip the meter
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*-[0-9a-f]{8}")
_MAX_RECORD = 64 * 1024
_PID_MAX = 2 ** 31


class ScratchError(RuntimeError):
    pass


class CapExceeded(ScratchError):
    pass


def _abs(path: Path | str) -> Path:
    if ".." in Path(path).parts:  # alias/../x names something else on disk than it does lexically
        raise ScratchError(f"{path}: '..' is not allowed in scratch paths")
    return Path(os.path.normpath(os.path.abspath(path)))


def root() -> Path:
    return _abs(os.environ.get("ANNOTATE_SCRATCH_ROOT") or DEFAULT_ROOT)


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError:
        raise ScratchError(f"{name}={value!r} is not a whole number of bytes") from None


def _blocks(n: int) -> int:
    return -(-n // BLOCK) * BLOCK


def _entry_bytes(info: os.stat_result) -> int:
    # Every entry costs at least a block (the copier charges the same); allocation for sparse files and clones.
    data = 0 if stat.S_ISDIR(info.st_mode) else _blocks(info.st_size)
    return max(BLOCK, data, getattr(info, "st_blocks", 0) * 512)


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
    """A small regular file's JSON, or None. Never follows a symlink, blocks on a FIFO, or raises on odd JSON."""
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
        except (ValueError, RecursionError):
            return None


def _policy(base: Path, total: int | None, min_free: int | None, headroom: int | None) -> tuple[int, int, int]:
    """The root's saved (total cap, floor, per-run headroom), written on first use. Caller holds the lock."""
    asked = {"total_cap": _env_int("ANNOTATE_SCRATCH_TOTAL_CAP", DEFAULT_TOTAL_CAP) if total is None else total,
             "floor": _env_int("ANNOTATE_SCRATCH_FLOOR", DEFAULT_FLOOR) if min_free is None else min_free,
             "headroom": _env_int("ANNOTATE_SCRATCH_HEADROOM", HEADROOM) if headroom is None else headroom}
    if not (all(type(v) is int for v in asked.values()) and asked["total_cap"] > 0
            and asked["floor"] >= 0 and 0 <= asked["headroom"] < asked["total_cap"]):
        raise ScratchError(f"invalid scratch policy {asked}: total must be above 0, floor and headroom 0 or more")
    saved = _read_json(base / ".policy.json")
    if not (isinstance(saved, dict) and all(type(saved.get(k)) is int and saved[k] >= 0 for k in asked)):
        if os.path.lexists(base / ".policy.json"):
            raise ScratchError(f"{base}/.policy.json is unreadable; fix or remove it while no runs are leased")
        _write(base, ".policy.json", asked)
        saved = asked
    if asked != {k: saved[k] for k in asked}:
        raise ScratchError(f"{base} keeps {json.dumps(saved, sort_keys=True)}; asked {json.dumps(asked, sort_keys=True)}. "
                           "Change .policy.json only while no runs are leased")
    return saved["total_cap"], saved["floor"], saved["headroom"]


# --- processes ---------------------------------------------------------------------------------

def _processes() -> dict[int, tuple[int, str]] | None:
    """pid -> (process group, start time) for every process, or None if ps cannot run."""
    try:
        with subprocess.Popen(["ps", "-A", "-o", "pid=,pgid=,lstart="], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as ps:
            stdout = ps.communicate(timeout=10)[0]
    except (OSError, subprocess.SubprocessError):
        return None
    if ps.returncode != 0:
        return None
    table = {}
    for line in stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and int(parts[0]) != ps.pid:
            table[int(parts[0])] = (int(parts[1]), parts[2].strip())
    return table


def _start(pid: int) -> str | None:
    table = _processes()
    return None if table is None or pid not in table else table[pid][1]


def _same(pid: int, start: str | None) -> bool | None:
    """True if pid is still the recorded process, False if it is gone or reused, None if unknown."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    table = _processes()
    if table is None or start is None:
        return None
    if pid not in table:
        return False
    return table[pid][1] == start


def _members(record: dict) -> list[list] | None:
    """[pid, start] of every process in the lease's group, or None if that cannot be known.

    A process group id is not reused while any member lives, so members are the lease's own unless
    the recorded leader is alive with a different start time (the id was reused after the group died).
    """
    pgid = record.get("pgid")
    if not pgid:
        return []
    table = _processes()
    if table is None:
        return None
    leader = table.get(pgid)
    if leader is not None and record.get("pid_start") is not None and leader[1] != record["pid_start"]:
        return []
    return sorted([pid, start] for pid, (group, start) in table.items() if group == pgid)


def _stop(procs: list[list], grace: float = GRACE) -> bool:
    """SIGINT, then SIGKILL after grace; each process is re-checked just before each signal. True once all are gone."""
    procs = [p for p in procs if p[0] != os.getpid()]
    for sig in (signal.SIGINT, signal.SIGKILL):
        for pid, start in procs:
            if _same(pid, start):  # only a confirmed match is signalled; unknown is never signalled
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + grace
        while True:
            procs = [p for p in procs if _same(*p) is not False]
            if not procs:
                return True
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
    return False


# --- records -----------------------------------------------------------------------------------

def _finite(value) -> bool:
    if value is None:
        return True
    if type(value) is int:
        return abs(value) < 2 ** 63
    return type(value) is float and math.isfinite(value)


def _pid(value) -> bool:
    return value is None or (type(value) is int and 0 < value < _PID_MAX)


def _valid(name: str, record) -> bool:
    try:
        return (isinstance(record, dict) and _NAME.fullmatch(name) is not None
                and record.get("state") in STATES
                and type(record.get("cap")) is int and 0 < record["cap"] < 2 ** 63
                and _pid(record.get("pid")) and _pid(record.get("pgid"))
                and (record.get("pid_start") is None or isinstance(record["pid_start"], str))
                and _finite(record.get("expires_at"))
                and type(record.get("ino")) is int and type(record.get("dev")) is int)
    except Exception:  # one odd record must never stop the others' cleanup
        return False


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
    if record.get("pgid") is None:
        return True  # a shell lease: held until its ttl or release
    members = _members(record)
    return members is None or bool(members)  # unknown counts as live: never delete on a guess


# --- deleting ----------------------------------------------------------------------------------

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

    Every member of the lease's process group (never this process) is stopped first.
    Raises OSError (the record is kept, the next reclaim retries) if the group cannot be listed
    or will not exit, a copy is running, or what sits at the run's path is not the directory
    the lease created (a symlink or another directory is left in place).
    """
    run = base / name
    members = _members(record)
    if members is None:
        raise OSError(f"{run}: cannot list its processes; left in place")
    if not _stop(members):
        raise OSError(f"{run}: a writer did not exit; left in place")
    with _flock(base / f".{name}.copy", blocking=wait):
        try:
            info = os.lstat(run)
        except FileNotFoundError:
            info = None
        if info is not None and not (stat.S_ISDIR(info.st_mode)
                                     and (info.st_ino, info.st_dev) == (record["ino"], record["dev"])):
            raise OSError(f"{run} is not the directory this lease created; left in place")
        if record["state"] != "deleting":
            try:
                _write(base, f"{name}.lease.json", {**record, "state": "deleting"})
            except OSError:
                pass  # a full disk must not block the delete that frees it; the old record still authorizes it
        freed = 0
        if info is not None:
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
    base = _abs(base) if base else root()
    with _locked(base):
        return _reclaim_locked(base)


# --- copying -----------------------------------------------------------------------------------

def _check_name(part: str) -> str:
    if part in ("", ".", "..") or "/" in part or "\0" in part:
        raise ScratchError(f"copy destination must be plain names inside the run, not {part!r}")
    return part


def _check_dest(dest: str) -> list[str]:
    if not dest or dest.startswith("/"):
        raise ScratchError(f"copy destination must be plain names inside the run, not {dest!r}")
    return [_check_name(p) for p in dest.split("/")]


def _open_dir(name: str, dir_fd: int, *, create: bool, exist_ok: bool, charge) -> int:
    """A subdirectory's descriptor, never through a symlink; created (and charged) if missing."""
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        if not create:
            raise
        charge(BLOCK)
        os.mkdir(name, 0o700, dir_fd=dir_fd)
    else:
        if not stat.S_ISDIR(info.st_mode):
            raise ScratchError(f"{name} in the run is a link or not a directory; refusing to write through it")
        if not exist_ok:
            raise FileExistsError(name)
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)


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
        """Under the run's copy lock (deleters take it too): the verified run dir descriptor and the budget left."""
        with _flock(self.base / f".{self.name}.copy"):
            record = _read_json(self.base / f"{self.name}.lease.json")
            if not _valid(self.name, record) or record["state"] != "leased":
                raise ScratchError(f"{self.path} is no longer leased")
            fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                if (info.st_ino, info.st_dev) != (record["ino"], record["dev"]):
                    raise ScratchError(f"{self.path} is not the directory this lease created")
                budget = [self.cap - self.used()]

                def charge(n: int, label=self.path) -> None:
                    if n > budget[0]:
                        raise CapExceeded(f"copying {label} into {self.path} would pass the {self.cap}-byte run cap")
                    budget[0] -= n
                yield fd, charge
            finally:
                os.close(fd)

    @staticmethod
    def _copy_file(src, name: str, dir_fd: int, charge) -> None:
        sfd = os.open(src, os.O_RDONLY | os.O_NONBLOCK)  # a FIFO opens without blocking, then is refused
        try:
            info = os.fstat(sfd)
            if not stat.S_ISREG(info.st_mode):
                raise ScratchError(f"{src} is not a regular file")
            os.set_blocking(sfd, True)
            try:
                old = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
            except FileNotFoundError:
                old = None
            if old is not None:
                if not stat.S_ISREG(old.st_mode):
                    raise ScratchError(f"{name} in the run is a link or not a file; refusing to replace it")
                os.unlink(name, dir_fd=dir_fd)  # a re-run replaces its own earlier copy
            dfd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
            try:
                written = 0
                while chunk := os.read(sfd, 1 << 20):
                    charge(_blocks(written + len(chunk)) - _blocks(written))
                    written += len(chunk)
                    view = memoryview(chunk)
                    while view:
                        view = view[os.write(dfd, view):]
                charge(max(BLOCK - _blocks(written), 0))  # every entry costs at least a block, as size() counts it
                os.fchmod(dfd, stat.S_IMODE(info.st_mode))  # not the flags: a Finder lock would block the delete
                os.utime(dfd, ns=(info.st_atime_ns, info.st_mtime_ns))
            finally:
                os.close(dfd)
        finally:
            os.close(sfd)

    def _copy_dir(self, src: str, dir_fd: int, charge, ignore, seen: frozenset) -> None:
        names = os.listdir(src)
        skip = set(ignore(src, names)) if ignore else set()
        for name in names:
            if name in skip:
                continue
            path = os.path.join(src, name)
            info = os.stat(path)  # source links are followed, as copytree(symlinks=False) does
            if stat.S_ISDIR(info.st_mode):
                if (info.st_dev, info.st_ino) in seen:
                    raise ScratchError(f"{path} loops back to a directory being copied")
                child = _open_dir(name, dir_fd, create=True, exist_ok=True, charge=charge)
                try:
                    self._copy_dir(path, child, charge, ignore, seen | {(info.st_dev, info.st_ino)})
                    os.fchmod(child, stat.S_IMODE(info.st_mode))
                    os.utime(child, ns=(info.st_atime_ns, info.st_mtime_ns))
                finally:
                    os.close(child)
            else:
                self._copy_file(path, name, dir_fd, charge)

    def _parent(self, parts: list[str], run_fd: int, charge) -> int:
        fd = os.dup(run_fd)
        for part in parts:
            try:
                nxt = _open_dir(part, fd, create=True, exist_ok=True, charge=charge)
            finally:
                os.close(fd)
            fd = nxt
        return fd

    def copytree(self, source: Path | str, dest: str = "page", *, ignore=None, dirs_exist_ok: bool = False,
                 **other) -> Path:
        """Copy a directory into <run>/<dest>, bounded as it writes and never through a link in the run."""
        if other:
            raise ScratchError(f"copytree options {sorted(other)} are not metered; allowed: {COPY_OPTIONS}")
        parts = _check_dest(dest)
        top = os.stat(source)
        if not stat.S_ISDIR(top.st_mode):
            raise ScratchError(f"{source} is not a directory")
        with self._writing() as (run_fd, charge):
            parent = self._parent(parts[:-1], run_fd, charge)
            try:
                target = _open_dir(parts[-1], parent, create=True, exist_ok=dirs_exist_ok, charge=charge)
                try:
                    self._copy_dir(os.fspath(source), target, charge, ignore, frozenset({(top.st_dev, top.st_ino)}))
                    os.fchmod(target, stat.S_IMODE(top.st_mode))
                    os.utime(target, ns=(top.st_atime_ns, top.st_mtime_ns))
                finally:
                    os.close(target)
            finally:
                os.close(parent)
        return self.path.joinpath(*parts)

    def copyfile(self, source: Path | str, dest: str) -> Path:
        parts = _check_dest(dest)
        with self._writing() as (run_fd, charge):
            parent = self._parent(parts[:-1], run_fd, charge)
            try:
                self._copy_file(os.fspath(source), parts[-1], parent, charge)
            finally:
                os.close(parent)
        return self.path.joinpath(*parts)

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


# --- admission ---------------------------------------------------------------------------------

def lease(label: str, cap: int = DEFAULT_RUN_CAP, *, pid: int | None = None, ttl: float | None = None,
          base: Path | None = None, total: int | None = None, min_free: int | None = None,
          headroom: int | None = None) -> Lease:
    """Admit a run if it fits the root's total cap and keeps the volume above its floor.

    pid makes it a process lease owning pid's process group (pid must lead it); otherwise a shell lease.
    """
    base = _abs(base) if base else root()
    if ttl is not None and not (type(ttl) in (int, float) and math.isfinite(ttl) and ttl > 0):
        raise ScratchError(f"ttl must be a finite number of seconds above 0, not {ttl}")
    if pid is not None and os.getpgid(pid) != pid:
        raise ScratchError(f"process {pid} does not lead its process group; a process lease owns that group")
    slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:40] or "run"
    with _locked(base):
        total, min_free, headroom = _policy(base, total, min_free, headroom)
        if type(cap) is not int or cap <= 0 or cap + headroom > total:
            raise CapExceeded(f"run cap {cap} plus headroom {headroom} must be between 1 and the total cap {total}")
        _reclaim_locked(base)
        records, _ = _records(base)
        runs = {n: size(base / n) for n in records}
        # Bytes no valid lease owns, counted entry by entry (records, policy, strays, suspect runs).
        other = sum(size(Path(e.path)) if e.is_dir(follow_symlinks=False) else _entry_bytes(e.stat(follow_symlinks=False))
                    for e in os.scandir(base) if e.name not in records)
        reserved = sum(max(r["cap"] + headroom, runs[n]) for n, r in records.items()) + other
        asked = cap + headroom + 2 * BLOCK  # the run, its headroom, its record and its copy lock
        if reserved + asked > total:
            raise CapExceeded(f"scratch total cap {total} bytes: {reserved} reserved or in use, "
                              f"{cap} + {headroom} headroom asked")
        growth = sum(max(r["cap"] + headroom - runs[n], 0) for n, r in records.items()) + asked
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
            "state": "leased", "cap": cap, "pid": pid, "pgid": pid, "pid_start": _start(pid) if pid else None,
            "label": label, "created_at": now, "expires_at": now + ttl if ttl else None,
            "ino": info.st_ino, "dev": info.st_dev})
    return Lease(base, name, cap)


def held(run: Path | str) -> Lease:
    """The live lease whose run dir is `run`; for tools that take a destination from the caller."""
    base, run = root(), _abs(run)
    records = _records(base)[0] if run.parent == base and base.is_dir() and not run.is_symlink() else {}
    record = records.get(run.name)
    if not record or not _live(record, time.time()):
        raise ScratchError(f"{run} is not a live scratch run; lease one: python3 scripts/scratch.py lease <label>")
    return Lease(base, run.name, record["cap"])


# --- process leases and the watchdog -----------------------------------------------------------

_PROCESS_LEASES: list[Lease] = []


def _own_group() -> int:
    """Make this process lead its own process group, so every child and grandchild can be stopped together."""
    if os.getpgrp() != os.getpid():
        try:
            os.setpgid(0, 0)
        except OSError as exc:
            raise ScratchError(f"cannot start a process group for the writers: {exc}") from None
    return os.getpgrp()


def _stop_my_group(grace: float) -> None:
    table = _processes()
    if table is not None:
        _stop([[pid, start] for pid, (group, start) in table.items() if group == os.getpgrp()], grace)


def lease_for_process(label: str, cap: int = DEFAULT_RUN_CAP, *, interval: float = INTERVAL, grace: float = GRACE,
                      **kwargs) -> Lease:
    """A lease owned by this process and its process group (this process becomes the group leader).

    Every child and grandchild started afterwards is in the group unless it leaves on purpose. The lease
    stays live while any member runs; a delete stops them all first. A watchdog checks the cap every
    `interval` seconds without taking any shared lock; on a breach, or if the check itself fails, the
    whole group gets SIGINT, then SIGKILL `grace` seconds later. At exit the other members are stopped
    and the run is released. If the group is killed, the next lease deletes the run.
    """
    _own_group()
    kwargs.setdefault("ttl", PROCESS_TTL)
    held_lease = lease(label, cap, pid=os.getpid(), **kwargs)
    _PROCESS_LEASES.append(held_lease)

    def finish():
        _stop_my_group(grace)
        held_lease.release()

    atexit.register(finish)
    watch(held_lease, interval, grace)
    return held_lease


def attach(run: Path | str, *, interval: float = INTERVAL, grace: float = GRACE) -> Lease:
    """Take exclusive ownership of a shell lease for this process's lifetime (for tools given a run dir).

    Refused while another live process holds it. The watchdog runs as for lease_for_process; at exit the
    other group members are stopped and the lease goes back to a shell lease with its ttl.
    """
    pgid = _own_group()
    target = held(run)
    path = target.base / f"{target.name}.lease.json"
    with _locked(target.base):
        record = _read_json(path)
        if not _valid(target.name, record) or record["state"] != "leased":
            raise ScratchError(f"{target.path} is no longer leased")
        if record.get("pgid") and _members(record) != []:
            raise ScratchError(f"{target.path} is in use by process group {record['pgid']}")
        _write(target.base, path.name, {**record, "pid": os.getpid(), "pgid": pgid, "pid_start": _start(os.getpid())})

    def detach():
        _stop_my_group(grace)
        with _locked(target.base):
            current = _read_json(path)
            if _valid(target.name, current) and current.get("pgid") == pgid:
                _write(target.base, path.name, {**current, "pid": None, "pgid": None, "pid_start": None})

    atexit.register(detach)
    watch(target, interval, grace)
    return target


def watch(held_lease: Lease, interval: float = INTERVAL, grace: float = GRACE) -> None:
    """Start the cap watchdog for a lease this process group writes into. It never takes a shared lock."""
    record = held_lease.base / f"{held_lease.name}.lease.json"

    def stop_group(reason: str) -> None:
        print(f"scratch: {held_lease.path}: {reason}; stopping process group {os.getpgrp()}", file=sys.stderr)
        os.killpg(os.getpgrp(), signal.SIGINT)  # this process too: KeyboardInterrupt in the main thread
        time.sleep(grace)
        os.killpg(os.getpgrp(), signal.SIGKILL)  # whatever ignored SIGINT; the next lease deletes the run

    def run():
        while True:
            try:
                if not record.exists():
                    return
                used = held_lease.used()
                if used > held_lease.cap:
                    stop_group(f"{used} bytes passed its {held_lease.cap}-byte cap")
            except Exception as exc:  # fail closed: a check that cannot run stops the writers
                stop_group(f"cap check failed ({exc!r})")
            time.sleep(interval)

    threading.Thread(target=run, daemon=True, name="scratch-cap").start()


def release_process_leases() -> int:
    """Release every lease this process took; for scripts that copy several pages in turn."""
    freed = 0
    while _PROCESS_LEASES:
        freed += _PROCESS_LEASES.pop().release()
    return freed


def copy_page(source: Path | str, label: str, cap: int = DEFAULT_RUN_CAP, **copytree_kwargs) -> Path:
    """The bench scripts' page copy: a process lease plus a capped copy into it."""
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
    p.add_argument("--cap", type=_bytes, default=DEFAULT_RUN_CAP, help="run cap, e.g. 4G")
    p.add_argument("--ttl", type=float, default=DEFAULT_TTL, help="seconds until reclaimable")
    p.add_argument("--copy", type=Path, help="page dir to copy into <run>/page")
    p = sub.add_parser("release", help="release and delete a run dir")
    p.add_argument("run")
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
