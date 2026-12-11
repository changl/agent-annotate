"""Capped scratch space for page copies (benches, perf runs, reviews).

Why: hand-made copies of a 3.4 GB page under /private/tmp/polldelta reached
97 GiB and filled the M1 Max. Every copy now goes through a lease here:

- one root (ANNOTATE_SCRATCH_ROOT, default /private/tmp/agent-annotate-scratch):
  a real directory owned by this user, never a symlink (its parent path is
  resolved, so /tmp and /private/tmp name the same root). Its total cap,
  free-space floor and per-run headroom are validated and saved in
  <root>/.policy.json the first time it is used; other values are refused.
- a per-run cap: Lease.copytree/copyfile write through directory descriptors
  (no link in the run is ever followed) and are bounded as they write, so a
  copy never puts more than the cap in a run; a file is replaced only once its
  new copy is complete. Writes a run makes later are checked every 2 s by the
  watchdog and at every admission; a run over its cap is revoked, stopped (its
  writers: SIGINT, then SIGKILL after 2 s) and deleted. That later check is
  periodic (the Checker's option A: macOS gives an unprivileged user no
  per-directory quota), so each run also reserves headroom sized for writers up
  to MAX_WRITE_RATE over the detection window.
- a total cap: a lease is admitted only if, for every leased run, the larger of
  its cap plus headroom and its measured size plus its metadata, plus every
  other byte in the root (the root itself included), plus its own cap, headroom
  and metadata fit the total.
- a free-space floor (40 GiB): a lease is refused if the volume could fall below
  it once every leased run reaches its cap plus headroom.
- states leased -> released -> deleting -> gone, every change under <root>/.lock;
  deleters also take the run's copy lock, so nothing is deleted under a copy.
  A process lease owns its writers: the processes of its process group that
  were not already there when it was taken. The lease stays live while any of
  them runs; a delete stops them, checks again that none is left, and only then
  deletes. Releasing deletes at once. A run whose writers are gone, whose ttl
  passed, which was revoked, or whose delete was cut short is finished by the
  next lease or reclaim. Only a run dir whose type, device and inode match its
  valid lease record is deleted: nothing outside the root, nothing without a
  record, nothing that replaced a run. Malformed records are reported, never
  acted on, and their bytes count against the total.
- process identity is pid plus boot id plus start time read with LC_ALL=C and
  TZ=UTC, so locale, time zone or a reboot never make a live run look dead.

Threat model: cooperating agents and scripts run by this one user. It bounds
mistakes (forgotten copies, crashed runs, oversized pages), not a hostile
process of the same user, which could delete anything anyway. Writers that
leave their process group on purpose (setsid, start_new_session) are not
contained. Accepted for Phase 0: the watchdog is a thread of the bench, so a
bench killed with SIGKILL leaves its surviving writers unwatched until the next
admission (Phase 1 fleet-disk-reaper).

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
META = 4 * BLOCK              # per run: its record, a record being rewritten, its copy lock, a revocation mark
DEFAULT_ROOT = Path("/private/tmp/agent-annotate-scratch" if sys.platform == "darwin" else "/tmp/agent-annotate-scratch")
DEFAULT_RUN_CAP = 4608 * MIB  # 4.5 GiB: one FLD page copy (3.4 GiB) plus server growth
INTERVAL = 2.0                # watchdog check, seconds; one check walks a 13k-file FLD copy in ~0.1 s CPU
SCAN_BUDGET = 0.25            # seconds one check is expected to take (not enforced from outside: accepted residual)
GRACE = 2.0                   # seconds between SIGINT and SIGKILL
MAX_WRITE_RATE = 400 * MIB    # supported writer throughput, bytes/s; page servers write far less
HEADROOM = 2 * GIB            # >= MAX_WRITE_RATE * (INTERVAL + SCAN_BUDGET + GRACE) = 1.66 GiB
DEFAULT_TOTAL_CAP = 20 * GIB  # three runs of cap + headroom (19.5 GiB)
DEFAULT_FLOOR = 40 * GIB      # the M1 Max's free-space floor
DEFAULT_TTL = 4 * 3600        # shell leases have no owner process
PROCESS_TTL = 24 * 3600       # last resort if the owner check cannot tell
STATES = ("leased", "released", "deleting")
COPY_OPTIONS = ("ignore", "dirs_exist_ok", "stage")  # anything else (symlinks=True, copy_function) would skip the meter
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*-[0-9a-f]{8}")
_MAX_RECORD = 64 * 1024
_PID_MAX = 2 ** 31


class ScratchError(RuntimeError):
    pass


class CapExceeded(ScratchError):
    pass


def _canon(path: Path | str) -> Path:
    """Absolute, with its parent directories resolved (/tmp is /private/tmp) but the last name kept as is."""
    if ".." in Path(path).parts:  # alias/../x names something else on disk than it does lexically
        raise ScratchError(f"{path}: '..' is not allowed in scratch paths")
    full = os.path.abspath(path)
    return Path(os.path.realpath(os.path.dirname(full))) / os.path.basename(full)


def root() -> Path:
    return _canon(os.environ.get("ANNOTATE_SCRATCH_ROOT") or DEFAULT_ROOT)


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
    """Bytes under path, symlinks not followed; an upper bound for APFS clones.

    A directory that cannot be read counts as one block (its contents cannot be seen; deletion repairs it).
    """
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
        except (FileNotFoundError, NotADirectoryError, PermissionError):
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

_BOOT: list[str] = []


def _boot_id() -> str:
    """This boot's identity, so a start time from before a reboot never matches."""
    if not _BOOT:
        boot = ""
        try:
            if sys.platform == "darwin":
                out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=10,
                                     env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout
                match = re.search(r"sec = (\d+)", out)
                boot = match[1] if match else ""
            else:
                boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except (OSError, subprocess.SubprocessError):
            boot = ""
        _BOOT.append(boot)
    return _BOOT[0]


def _processes() -> dict[int, tuple[int, str]] | None:
    """pid -> (process group, identity) for every process, or None if ps cannot run.

    The identity is boot id + start time, read with LC_ALL=C and TZ=UTC so it is the same string
    whatever locale or time zone the reader runs under.
    """
    boot = _boot_id()
    try:
        with subprocess.Popen(["ps", "-A", "-o", "pid=,pgid=,lstart="], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True,
                              env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}) as ps:
            stdout = ps.communicate(timeout=10)[0]
    except (OSError, subprocess.SubprocessError):
        return None
    if ps.returncode != 0 or not boot:
        return None
    table = {}
    for line in stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and int(parts[0]) != ps.pid:
            table[int(parts[0])] = (int(parts[1]), f"{boot}|{parts[2].strip()}")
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


def _group(pgid: int, leader_start: str | None, foreign: list, table) -> list[list]:
    """The writers: members of the group that were not in it when the lease was taken."""
    leader = table.get(pgid)
    if leader is not None and leader_start is not None and leader[1] != leader_start:
        return []  # the group id was reused after the lease's group died
    skip = {(p, s) for p, s in foreign}
    return sorted([pid, start] for pid, (group, start) in table.items() if group == pgid and (pid, start) not in skip)


def _members(record: dict) -> list[list] | None:
    """[pid, identity] of the lease's writers, or None if that cannot be known."""
    if not record.get("pgid"):
        return []
    table = _processes()
    if table is None:
        return None
    return _group(record["pgid"], record.get("pid_start"), record.get("foreign", []), table)


def _signal(procs: list[list], sig: int) -> None:
    for pid, start in procs:
        if pid != os.getpid() and _same(pid, start):  # only a confirmed match is signalled; unknown never is
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass


def _stop(procs: list[list], grace: float = GRACE) -> bool:
    """SIGINT, then SIGKILL after grace; each process is re-checked just before each signal. True once all are gone."""
    procs = [p for p in procs if p[0] != os.getpid()]
    for sig in (signal.SIGINT, signal.SIGKILL):
        _signal(procs, sig)
        deadline = time.monotonic() + grace
        while True:
            procs = [p for p in procs if _same(*p) is not False]
            if not procs:
                return True
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
    return False


def _quiesce(record: dict, grace: float = GRACE) -> bool:
    """Stop the lease's writers, then look again (a member may have forked meanwhile); True only when none is left."""
    for _ in range(3):
        members = _members(record)
        if members is None:
            return False
        members = [m for m in members if m[0] != os.getpid()]
        if not members:
            return True
        if not _stop(members, grace):
            return False
    members = _members(record)
    return members is not None and not [m for m in members if m[0] != os.getpid()]


# --- records -----------------------------------------------------------------------------------

def _finite(value) -> bool:
    if value is None:
        return True
    if type(value) is int:
        return abs(value) < 2 ** 63
    return type(value) is float and math.isfinite(value)


def _pid(value) -> bool:
    return value is None or (type(value) is int and 0 < value < _PID_MAX)


def _procs(value) -> bool:
    return isinstance(value, list) and len(value) < 10_000 and all(
        isinstance(p, list) and len(p) == 2 and _pid(p[0]) and p[0] is not None and isinstance(p[1], str) for p in value)


def _valid(name: str, record) -> bool:
    try:
        return (isinstance(record, dict) and _NAME.fullmatch(name) is not None
                and record.get("state") in STATES
                and type(record.get("cap")) is int and 0 < record["cap"] < 2 ** 63
                and _pid(record.get("pid")) and _pid(record.get("pgid"))
                and (record.get("pid_start") is None or isinstance(record["pid_start"], str))
                and _procs(record.get("foreign", []))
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


def _revoked(base: Path, name: str) -> bool:
    return os.path.lexists(base / f".{name}.revoked")


def _live(base: Path, name: str, record: dict, now: float) -> bool:
    if record["state"] != "leased" or _revoked(base, name):
        return False
    if record.get("expires_at") is not None and record["expires_at"] < now:
        return False
    if record.get("pgid") is None:
        return True  # a shell lease: held until its ttl or release
    members = _members(record)
    return members is None or bool(members)  # unknown counts as live: never delete on a guess


# --- deleting ----------------------------------------------------------------------------------

def _chmod_dir(name: str, dir_fd: int) -> None:
    """Owner rwx on a directory just checked with lstat (Linux has no lchmod; a dir is not a link)."""
    try:
        os.chmod(name, 0o700, dir_fd=dir_fd, follow_symlinks=False)
    except NotImplementedError:
        os.chmod(name, 0o700, dir_fd=dir_fd)


def _make_removable(dir_fd: int, path: str) -> None:
    """Give every directory inside the (verified) run owner rwx and clear file flags, never following a link."""
    for entry in os.scandir(dir_fd):
        try:
            info = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        if hasattr(os, "chflags") and getattr(info, "st_flags", 0):
            try:
                os.chflags(os.path.join(path, entry.name), 0, follow_symlinks=False)  # Finder "Locked"
            except OSError:
                pass
        if stat.S_ISDIR(info.st_mode):
            _chmod_dir(entry.name, dir_fd)
            child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dir_fd)
            try:
                _make_removable(child, os.path.join(path, entry.name))
            finally:
                os.close(child)


def _remove(parent_fd: int, name: str, path: str) -> None:
    """Delete a directory below parent_fd: repair permissions inside it, then rmtree relative to the descriptor."""
    info = _lstat_at(name, parent_fd)
    if info is None:
        return
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(f"{path} is a link or not a directory; left in place")
    _chmod_dir(name, parent_fd)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    try:
        _make_removable(fd, path)
    finally:
        os.close(fd)
    shutil.rmtree(name, dir_fd=parent_fd)  # descriptor-based: never follows a link out


def _delete(base: Path, name: str, record: dict, *, wait: bool = False) -> int:
    """-> deleting -> gone, holding the run's copy lock. Caller holds the root lock.

    The lease's writers (never this process) are stopped first and checked again.
    Raises OSError (the record is kept, the next reclaim retries) if the writers cannot be listed
    or will not exit, a copy is running, or what sits at the run's path is not the directory
    the lease created (a symlink or another directory is left in place).
    """
    run = base / name
    if not _quiesce(record):
        raise OSError(f"{run}: its writers could not be listed or did not exit; left in place")
    with _flock(base / f".{name}.copy", blocking=wait):
        base_fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                info = os.stat(name, dir_fd=base_fd, follow_symlinks=False)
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
                freed = size(run)  # never raises; the delete does not depend on it
                _remove(base_fd, name, str(run))
        finally:
            os.close(base_fd)
        (base / f"{name}.lease.json").unlink(missing_ok=True)
    for leftover in (f".{name}.copy", f".{name}.revoked"):
        (base / leftover).unlink(missing_ok=True)
    return freed


def _reclaim_locked(base: Path) -> list[dict]:
    """Delete released, deleting, revoked, dead, expired and over-cap runs. Caller holds the lock."""
    now, done = time.time(), []
    for name, record in _records(base)[0].items():
        try:
            if _live(base, name, record, now):
                used = size(base / name)
                if used <= record["cap"]:
                    continue
                reason = f"over its cap ({used} > {record['cap']} bytes)"
            elif _revoked(base, name):
                reason = "revoked by its watchdog"
            else:
                reason = record["state"] if record["state"] != "leased" else "owner gone or ttl passed"
            done.append({"name": name, "reason": reason, "freed": _delete(base, name, record)})
        except OSError as exc:  # kept; counted at its measured size; retried next time; the others go on
            done.append({"name": name, "reason": "kept", "freed": 0, "error": str(exc)})
    return done


def reclaim(base: Path | None = None) -> list[dict]:
    base = _canon(base) if base else root()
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


def _lstat_at(name: str, dir_fd: int):
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _open_dir(name: str, dir_fd: int, *, create: bool, exist_ok: bool, charge) -> int:
    """A subdirectory's descriptor, never through a symlink; created (and charged first) if missing."""
    info = _lstat_at(name, dir_fd)
    if info is None:
        if not create:
            raise FileNotFoundError(name)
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
    def _writing(self, label):
        """Under the run's copy lock (deleters take it too): the verified run dir descriptor and the meter."""
        with _flock(self.base / f".{self.name}.copy"):
            record = _read_json(self.base / f"{self.name}.lease.json")
            if not _valid(self.name, record) or record["state"] != "leased" or _revoked(self.base, self.name):
                raise ScratchError(f"{self.path} is no longer leased")
            fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                if (info.st_ino, info.st_dev) != (record["ino"], record["dev"]):
                    raise ScratchError(f"{self.path} is not the directory this lease created")
                budget = [self.cap - self.used()]

                def charge(n: int) -> None:
                    if n > budget[0]:
                        raise CapExceeded(f"copying {label} into {self.path} would pass the {self.cap}-byte run cap")
                    budget[0] -= n

                def credit(n: int) -> None:
                    budget[0] += n
                charge.credit = credit
                yield fd, charge
            finally:
                os.close(fd)

    @staticmethod
    def _copy_file(src, name: str, dir_fd: int, charge) -> None:
        """Copy one regular file to name in dir_fd, metered. An existing file is replaced only once the copy is complete."""
        sfd = os.open(src, os.O_RDONLY | os.O_NONBLOCK)  # a FIFO opens without blocking, then is refused
        try:
            info = os.fstat(sfd)
            if not stat.S_ISREG(info.st_mode):
                raise ScratchError(f"{src} is not a regular file")
            os.set_blocking(sfd, True)
            old = _lstat_at(name, dir_fd)
            if old is not None and not stat.S_ISREG(old.st_mode):
                raise ScratchError(f"{name} in the run is a link or not a file; refusing to replace it")
            target = name if old is None else f".{name}.scratch-{secrets.token_hex(4)}"
            charge(BLOCK)  # the entry, charged before it is created
            dfd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
            try:
                written = 0
                while chunk := os.read(sfd, 1 << 20):
                    charge(max(_blocks(written + len(chunk)), BLOCK) - max(_blocks(written), BLOCK))
                    written += len(chunk)
                    view = memoryview(chunk)
                    while view:
                        view = view[os.write(dfd, view):]
                os.fchmod(dfd, stat.S_IMODE(info.st_mode))  # not the flags: a Finder lock would block the delete
                os.utime(dfd, ns=(info.st_atime_ns, info.st_mtime_ns))
            except BaseException:
                os.close(dfd)
                dfd = -1
                os.unlink(target, dir_fd=dir_fd)
                charge.credit(max(_blocks(written), BLOCK))
                raise
            finally:
                if dfd >= 0:
                    os.close(dfd)
            if old is not None:
                os.replace(target, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                charge.credit(_entry_bytes(old))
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

    @staticmethod
    def _parent(parts: list[str], run_fd: int, charge, create: bool = True) -> int:
        fd = os.dup(run_fd)
        for part in parts:
            try:
                nxt = _open_dir(part, fd, create=create, exist_ok=True, charge=charge)
            finally:
                os.close(fd)
            fd = nxt
        return fd

    def exists(self, dest: str) -> bool:
        """Whether <run>/<dest> exists, without following any link inside the run (a link raises)."""
        parts = _check_dest(dest)
        with self._writing(dest) as (run_fd, charge):
            try:
                parent = self._parent(parts[:-1], run_fd, charge, create=False)
            except FileNotFoundError:
                return False
            try:
                info = _lstat_at(parts[-1], parent)
            finally:
                os.close(parent)
        if info is not None and stat.S_ISLNK(info.st_mode):
            raise ScratchError(f"{dest} in the run is a link")
        return info is not None

    def copytree(self, source: Path | str, dest: str = "page", *, ignore=None, dirs_exist_ok: bool = False,
                 stage: bool = False, **other) -> Path:
        """Copy a directory into <run>/<dest>, bounded as it writes and never through a link in the run.

        stage=True copies into a hidden sibling and renames it into place only when complete
        (a leftover from an interrupted attempt is removed first), so a partial copy is never published.
        """
        if other:
            raise ScratchError(f"copytree options {sorted(other)} are not metered; allowed: {COPY_OPTIONS}")
        parts = _check_dest(dest)
        top = os.stat(source)
        if not stat.S_ISDIR(top.st_mode):
            raise ScratchError(f"{source} is not a directory")
        with self._writing(source) as (run_fd, charge):
            parent = self._parent(parts[:-1], run_fd, charge)
            try:
                final = parts[-1]
                name = final
                if stage:
                    if _lstat_at(final, parent) is not None:
                        raise FileExistsError(final)
                    name = f".{final}.partial"
                    if _lstat_at(name, parent) is not None:  # an interrupted attempt's partial copy
                        leftover = self.path.joinpath(*parts[:-1], name)
                        removed = size(leftover)
                        _remove(parent, name, str(leftover))
                        charge.credit(removed)
                target = _open_dir(name, parent, create=True, exist_ok=dirs_exist_ok and not stage, charge=charge)
                try:
                    self._copy_dir(os.fspath(source), target, charge, ignore, frozenset({(top.st_dev, top.st_ino)}))
                    os.fchmod(target, stat.S_IMODE(top.st_mode))
                    os.utime(target, ns=(top.st_atime_ns, top.st_mtime_ns))
                finally:
                    os.close(target)
                if stage:
                    os.rename(name, final, src_dir_fd=parent, dst_dir_fd=parent)
            finally:
                os.close(parent)
        return self.path.joinpath(*parts)

    def copyfile(self, source: Path | str, dest: str) -> Path:
        parts = _check_dest(dest)
        with self._writing(source) as (run_fd, charge):
            parent = self._parent(parts[:-1], run_fd, charge)
            try:
                self._copy_file(os.fspath(source), parts[-1], parent, charge)
            finally:
                os.close(parent)
        return self.path.joinpath(*parts)

    def write(self, dest: str, data: bytes) -> Path:
        """Write small generated bytes (a registry) to <run>/<dest> through the same metered, link-safe copier."""
        with tempfile.NamedTemporaryFile(prefix="scratch-write-") as tmp:
            tmp.write(data)
            tmp.flush()
            return self.copyfile(tmp.name, dest)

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
          headroom: int | None = None, foreign: list | None = None) -> Lease:
    """Admit a run if it fits the root's total cap and keeps the volume above its floor.

    pid makes it a process lease owning pid's process group (pid must lead it), minus `foreign`
    ([pid, identity] of processes already in that group); otherwise a shell lease.
    """
    base = _canon(base) if base else root()
    if ttl is not None and not (type(ttl) in (int, float) and math.isfinite(ttl) and ttl > 0):
        raise ScratchError(f"ttl must be a finite number of seconds above 0, not {ttl}")
    if pid is not None and os.getpgid(pid) != pid:
        raise ScratchError(f"process {pid} does not lead its process group; a process lease owns that group")
    slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:40] or "run"
    with _locked(base):
        total, min_free, headroom = _policy(base, total, min_free, headroom)
        if type(cap) is not int or cap <= 0 or cap + headroom + META > total:
            raise CapExceeded(f"run cap {cap} plus headroom {headroom} must be between 1 and the total cap {total}")
        _reclaim_locked(base)
        records, _ = _records(base)
        runs = {n: size(base / n) for n in records}
        owned = {n for n in records} | {f"{n}.lease.json" for n in records} | {f".{n}.copy" for n in records} \
            | {f".{n}.revoked" for n in records}
        # The root itself and every byte in it no valid lease owns (strays, suspect runs, the lock, the policy).
        other = _entry_bytes(os.lstat(base)) + sum(
            size(Path(e.path)) if e.is_dir(follow_symlinks=False) else _entry_bytes(e.stat(follow_symlinks=False))
            for e in os.scandir(base) if e.name not in owned)
        reserved = sum(max(r["cap"] + headroom, runs[n]) + META for n, r in records.items()) + other
        asked = cap + headroom + META
        if reserved + asked > total:
            raise CapExceeded(f"scratch total cap {total} bytes: {reserved} reserved or in use, "
                              f"{cap} + {headroom} headroom asked")
        growth = sum(max(r["cap"] + headroom - runs[n], 0) + META for n, r in records.items()) + asked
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
            "foreign": foreign or [], "label": label, "created_at": now,
            "expires_at": now + ttl if ttl else None, "ino": info.st_ino, "dev": info.st_dev})
    return Lease(base, name, cap)


def held(run: Path | str) -> Lease:
    """The live lease whose run dir is `run`; for tools that take a destination from the caller."""
    base, run = root(), _canon(run)
    records = _records(base)[0] if run.parent == base and base.is_dir() and not run.is_symlink() else {}
    record = records.get(run.name)
    if not record or not _live(base, run.name, record, time.time()):
        raise ScratchError(f"{run} is not a live scratch run; lease one: python3 scripts/scratch.py lease <label>")
    return Lease(base, run.name, record["cap"])


# --- process leases and the watchdog -----------------------------------------------------------

_PROCESS_LEASES: list[Lease] = []


def _own_group() -> tuple[int, list[list]]:
    """Lead a process group for the writers. Returns it and the processes already in it (left alone).

    A bench run as `bench | tee` may already lead a group that holds tee; those processes are foreign.
    """
    if os.getpgrp() != os.getpid():
        try:
            os.setpgid(0, 0)
        except OSError as exc:
            raise ScratchError(f"cannot start a process group for the writers: {exc}") from None
    table = _processes()
    if table is None:
        raise ScratchError("cannot list processes (ps), so the lease's writers could not be told apart")
    pgid = os.getpgrp()
    foreign = sorted([pid, start] for pid, (group, start) in table.items() if group == pgid and pid != os.getpid())
    return pgid, foreign


def _my_writers(foreign: list) -> list[list] | None:
    table = _processes()
    if table is None:
        return None
    me = table.get(os.getpid(), (0, None))[1]
    return [m for m in _group(os.getpgrp(), me, foreign, table) if m[0] != os.getpid()]


def lease_for_process(label: str, cap: int = DEFAULT_RUN_CAP, *, interval: float = INTERVAL, grace: float = GRACE,
                      **kwargs) -> Lease:
    """A lease owned by this process and the processes it starts (its process group, minus what was already in it).

    The lease stays live while any of them runs; a delete stops them all first. A watchdog checks the cap
    every `interval` seconds without taking any shared lock; on a breach, or if the check itself fails, it
    marks the run revoked and signals the writers and this process (SIGINT, then SIGKILL `grace` seconds
    later). At exit the other writers are stopped and the run is released. If everything is killed, the next
    lease deletes the run.
    """
    pgid, foreign = _own_group()
    kwargs.setdefault("ttl", PROCESS_TTL)
    held_lease = lease(label, cap, pid=os.getpid(), foreign=foreign, **kwargs)
    _PROCESS_LEASES.append(held_lease)

    def finish():
        writers = _my_writers(foreign)
        if writers:
            _stop(writers, grace)
        held_lease.release()

    atexit.register(finish)
    watch(held_lease, foreign, interval, grace)
    return held_lease


def attach(run: Path | str, *, interval: float = INTERVAL, grace: float = GRACE) -> Lease:
    """Take exclusive ownership of a shell lease for this process's lifetime (for tools given a run dir).

    Refused while another live process holds it, or if the run dir is not the one the lease created.
    The watchdog runs as for lease_for_process. At exit the other writers are stopped; then the lease goes
    back to a shell lease with its ttl, unless it was revoked (then it is released) or its writers did not
    stop (then this process's ownership is kept, so the next admission handles the run).
    """
    pgid, foreign = _own_group()
    target = held(run)
    path = target.base / f"{target.name}.lease.json"
    with _locked(target.base):
        record = _read_json(path)
        if not _valid(target.name, record) or record["state"] != "leased":
            raise ScratchError(f"{target.path} is no longer leased")
        info = os.lstat(target.path)
        if not stat.S_ISDIR(info.st_mode) or (info.st_ino, info.st_dev) != (record["ino"], record["dev"]):
            raise ScratchError(f"{target.path} is not the directory this lease created")
        if record.get("pgid") and _members(record) != []:
            raise ScratchError(f"{target.path} is in use by process group {record['pgid']}")
        _write(target.base, path.name, {**record, "pid": os.getpid(), "pgid": pgid,
                                        "pid_start": _start(os.getpid()), "foreign": foreign})

    def detach():
        writers = _my_writers(foreign)
        stopped = writers is not None and (not writers or _stop(writers, grace))
        if _revoked(target.base, target.name):
            if stopped:
                target.release()
            return
        if not stopped:
            return  # keep ownership: the next admission stops and deletes the run
        with _locked(target.base):
            current = _read_json(path)
            if _valid(target.name, current) and current.get("pgid") == pgid:
                _write(target.base, path.name, {**current, "pid": None, "pgid": None, "pid_start": None, "foreign": []})

    atexit.register(detach)
    watch(target, foreign, interval, grace)
    return target


def watch(held_lease: Lease, foreign: list | None = None, interval: float = INTERVAL, grace: float = GRACE) -> None:
    """Start the cap watchdog for a lease this process group writes into. It never takes a shared lock."""
    record = held_lease.base / f"{held_lease.name}.lease.json"
    foreign = foreign or []

    def kill_all() -> None:
        _signal(_my_writers(foreign) or [], signal.SIGKILL)
        os.kill(os.getpid(), signal.SIGKILL)  # whatever ignored SIGINT; the next lease deletes the run

    def stop_writers(reason: str) -> None:
        # Signal first and schedule the SIGKILL on its own timer, so nothing below (a blocked stderr) delays them.
        # A daemon timer: shutdown does not wait for it, so a clean exit still releases the run; it can still
        # fire while an exit handler is blocked.
        timer = threading.Timer(grace, kill_all)
        timer.daemon = True
        timer.start()
        try:
            os.close(os.open(held_lease.base / f".{held_lease.name}.revoked",
                             os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))
        except OSError:
            pass  # the SIGKILL still follows; the next admission revokes it by size
        _signal(_my_writers(foreign) or [], signal.SIGINT)
        os.kill(os.getpid(), signal.SIGINT)  # KeyboardInterrupt in the main thread
        try:
            print(f"scratch: {held_lease.path}: {reason}; stopping its writers", file=sys.stderr, flush=True)
        except Exception:
            pass

    def run():
        while True:
            try:
                if not record.exists():
                    return
                used = held_lease.used()
                if used > held_lease.cap:
                    stop_writers(f"{used} bytes passed its {held_lease.cap}-byte cap")
                    return
            except Exception as exc:  # fail closed: a check that cannot run stops the writers
                stop_writers(f"cap check failed ({exc!r})")
                return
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
    base = _canon(base) if base else root()
    if not base.is_dir():
        return {"root": str(base), "used": 0, "runs": [], "suspect_records": []}
    with _locked(base):
        now = time.time()
        records, suspect = _records(base)
        runs = [{"name": n, **r, "live": _live(base, n, r, now), "revoked": _revoked(base, n), "used": size(base / n)}
                for n, r in records.items()]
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
    sub.add_parser("reclaim", help="delete released, dead, expired, revoked and over-cap runs")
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
            run, base = _canon(args.run), root()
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
