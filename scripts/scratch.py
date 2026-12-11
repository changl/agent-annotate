"""Capped scratch space for page copies (benches, perf runs, reviews).

Why: hand-made copies of a 3.4 GB page under /private/tmp/polldelta reached
97 GiB and filled the M1 Max. Every copy now goes through a lease here:

- one root (ANNOTATE_SCRATCH_ROOT, default /private/tmp/agent-annotate-scratch):
  a real directory owned by this user, never a symlink;
- a per-run cap: copies through Lease.copytree are bounded as they are written,
  so a copy never puts more than the cap in a run; anything a run writes later
  is checked by the process watchdog every 2 s and at every admission, and a run
  over its cap is deleted;
- a total cap: a lease is admitted only if the caps of every leased run, plus
  any bytes in the root that no lease owns, plus its own cap fit the total;
- a free-space floor (40 GiB): a lease is refused if the volume could fall below
  it once every leased run reaches its cap;
- states leased -> released -> deleting -> gone, every change under <root>/.lock.
  Releasing deletes at once. A run whose owner pid died, whose ttl passed, or
  whose delete was cut short is finished by the next lease or reclaim. Nothing
  outside the root, and nothing without a valid lease record, is deleted;
  malformed records are reported and their bytes still count against the total.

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
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

GIB = 1024 ** 3
DEFAULT_ROOT = Path("/private/tmp/agent-annotate-scratch" if sys.platform == "darwin" else "/tmp/agent-annotate-scratch")
DEFAULT_RUN_CAP = 6 * GIB     # one FLD page copy (3.4 GB) plus server growth
DEFAULT_TOTAL_CAP = 20 * GIB  # three such runs
DEFAULT_FLOOR = 40 * GIB      # the M1 Max's free-space floor
DEFAULT_TTL = 4 * 3600        # shell leases have no live owner pid
PROCESS_TTL = 24 * 3600       # bounds a process lease whose pid gets reused
GRACE = 10.0                  # seconds the watchdog waits after SIGINT before killing
STATES = ("leased", "released", "deleting")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*-[0-9a-f]{8}")
_DEST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")


class ScratchError(RuntimeError):
    pass


class CapExceeded(ScratchError):
    pass


def _abs(path: Path | str) -> Path:
    return Path(os.path.normpath(os.path.abspath(path)))


def root() -> Path:
    return _abs(os.environ.get("ANNOTATE_SCRATCH_ROOT") or DEFAULT_ROOT)


def total_cap() -> int:
    return int(os.environ.get("ANNOTATE_SCRATCH_TOTAL_CAP") or DEFAULT_TOTAL_CAP)


def floor() -> int:
    value = os.environ.get("ANNOTATE_SCRATCH_FLOOR")
    return DEFAULT_FLOOR if value is None or value == "" else int(value)


def size(path: Path) -> int:
    """Logical bytes under path, symlinks not followed (an upper bound for APFS clones)."""
    total = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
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
def _locked(base: Path):
    _check_root(base)
    fd = os.open(base / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _valid(name: str, record) -> bool:
    return (isinstance(record, dict) and _NAME.fullmatch(name) is not None
            and record.get("state") in STATES
            and isinstance(record.get("cap"), int) and record["cap"] > 0
            and (record.get("pid") is None or isinstance(record["pid"], int))
            and (record.get("expires_at") is None or isinstance(record["expires_at"], (int, float))))


def _records(base: Path) -> tuple[dict[str, dict], list[str]]:
    """Valid lease records by run name, and the names of records that are not valid (never acted on)."""
    good, suspect = {}, []
    for path in base.glob("*.lease.json"):
        name = path.name[: -len(".lease.json")]
        try:
            record = None if path.is_symlink() else json.loads(path.read_text())
        except (OSError, ValueError):
            record = None
        if _valid(name, record):
            good[name] = record
        else:
            suspect.append(path.name)
    return good, sorted(suspect)


def _write(base: Path, name: str, record: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=base, prefix=".rec-")  # O_EXCL: never through a planted symlink
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(record))
    os.replace(tmp, base / f"{name}.lease.json")


def _rmtree(path: Path) -> None:
    def retry(func, target, _exc):  # copied pages can hold read-only directories
        os.chmod(os.path.dirname(target), 0o700)
        if os.path.isdir(target) and not os.path.islink(target):
            os.chmod(target, 0o700)
        func(target)
    shutil.rmtree(path, onexc=retry) if sys.version_info >= (3, 12) else shutil.rmtree(path, onerror=retry)


def _delete(base: Path, name: str, record: dict) -> int:
    """released/dead -> deleting -> gone. Caller holds the lock. Raises OSError if the run cannot go yet."""
    if record.get("state") != "deleting":
        try:
            _write(base, name, {**record, "state": "deleting"})
        except OSError:
            pass  # a full disk must not block the delete that frees it; the old record still authorizes it
    run = base / name
    freed = size(run) if run.is_dir() and not run.is_symlink() else 0
    if run.is_symlink():
        run.unlink()
    elif run.exists():
        _rmtree(run)
    (base / f"{name}.lease.json").unlink(missing_ok=True)
    return freed


def _live(record: dict, now: float) -> bool:
    if record.get("state") != "leased":
        return False
    if record.get("expires_at") is not None and record["expires_at"] < now:
        return False
    return record.get("pid") is None or _alive(record["pid"])


def _unmanaged(base: Path, names) -> int:
    """Bytes in the root no valid lease owns: counted against the total, never deleted."""
    total = 0
    for entry in os.scandir(base):
        stem = entry.name[: -len(".lease.json")] if entry.name.endswith(".lease.json") else entry.name
        if entry.name == ".lock" or stem in names:
            continue
        total += size(Path(entry.path)) if entry.is_dir(follow_symlinks=False) else entry.stat(follow_symlinks=False).st_size
    return total


def _reclaim_locked(base: Path) -> list[dict]:
    """Delete released, deleting, dead, expired and over-cap runs. Caller holds the lock."""
    now, done = time.time(), []
    records, _ = _records(base)
    for name, record in records.items():
        if _live(record, now):
            used = size(base / name)
            if used <= record["cap"]:
                continue
            reason = f"over its cap ({used} > {record['cap']} bytes)"
        else:
            reason = record["state"] if record["state"] != "leased" else "owner gone or ttl passed"
        try:
            done.append({"name": name, "reason": reason, "freed": _delete(base, name, record)})
        except OSError as exc:  # keep the record; the next reclaim retries
            done.append({"name": name, "reason": reason, "freed": 0, "error": str(exc)})
    return done


def reclaim(base: Path | None = None) -> list[dict]:
    base = base or root()
    with _locked(base):
        return _reclaim_locked(base)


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

    def copytree(self, source: Path | str, dest: str = "page", **kwargs) -> Path:
        """shutil.copytree into <run>/<dest>, bounded as it writes: it stops before the byte that would pass the cap."""
        if not _DEST.fullmatch(dest):
            raise ScratchError(f"copy destination must be one plain name inside the run, not {dest!r}")
        record = self.base / f"{self.name}.lease.json"
        fd = os.open(self.base / f".{self.name}.copy", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)  # one copy per run at a time, so two cannot spend one budget
            budget = [self.cap - self.used()]

            def copy(src, dst):
                if not record.exists():
                    raise ScratchError(f"{self.path} was released during the copy")
                with open(src, "rb") as fin, open(dst, "xb") as fout:
                    while chunk := fin.read(1 << 20):
                        if len(chunk) > budget[0]:
                            raise CapExceeded(f"copying {source} into {self.path} would pass the {self.cap}-byte run cap")
                        budget[0] -= len(chunk)
                        fout.write(chunk)
                shutil.copystat(src, dst)
                return dst

            target = self.path / dest
            # CapExceeded is not an OSError, so copytree stops at once instead of collecting it.
            shutil.copytree(source, target, copy_function=copy, **kwargs)
            return target
        finally:
            os.close(fd)

    def release(self) -> int:
        """leased -> released -> deleting -> gone, under the lock. Returns bytes freed."""
        with _locked(self.base):
            record = _records(self.base)[0].get(self.name)
            if record is None:
                return 0
            record = {**record, "state": "released"}
            _write(self.base, self.name, record)
            freed = _delete(self.base, self.name, record)
            (self.base / f".{self.name}.copy").unlink(missing_ok=True)
            return freed


def lease(label: str, cap: int = DEFAULT_RUN_CAP, *, pid: int | None = None, ttl: float | None = None,
          base: Path | None = None, total: int | None = None, min_free: int | None = None) -> Lease:
    """Admit a run if it fits the total cap and keeps the volume above the free-space floor."""
    base = _abs(base) if base else root()
    total = total_cap() if total is None else total
    min_free = floor() if min_free is None else min_free
    if not isinstance(cap, int) or cap <= 0 or cap > total:
        raise CapExceeded(f"run cap {cap} must be between 1 and the total cap {total}")
    if ttl is not None and not (math.isfinite(ttl) and ttl > 0):
        raise ScratchError(f"ttl must be a finite number of seconds above 0, not {ttl}")
    slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:40] or "run"
    with _locked(base):
        _reclaim_locked(base)
        records, _ = _records(base)
        # Every record left after the reclaim keeps its reservation, even one that expired a moment ago.
        reserved = sum(r["cap"] for r in records.values()) + _unmanaged(base, records)
        if reserved + cap > total:
            raise CapExceeded(f"scratch total cap {total} bytes: {reserved} reserved or unowned, {cap} asked")
        growth = sum(max(r["cap"] - size(base / n), 0) for n, r in records.items()) + cap
        free = shutil.disk_usage(base).free
        if free - growth < min_free:
            raise CapExceeded(f"{free} bytes free; {growth} more could be written, leaving less than the "
                              f"{min_free}-byte floor")
        name = f"{slug}-{secrets.token_hex(4)}"
        now = time.time()
        # The record comes first, so a crash before mkdir leaves an owned (and reclaimable) name.
        _write(base, name, {"state": "leased", "cap": cap, "pid": pid, "label": label, "created_at": now,
                            "expires_at": now + ttl if ttl else None})
        (base / name).mkdir(mode=0o700)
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


def lease_for_process(label: str, cap: int = DEFAULT_RUN_CAP, *, interval: float = 2.0, grace: float = GRACE,
                      **kwargs) -> Lease:
    """A lease tied to this process: released at exit, reclaimed by the next lease if the process is killed.

    A watchdog checks the run cap every `interval` seconds. On a breach it sends this process
    SIGINT (KeyboardInterrupt in the main thread; the run is deleted at exit). If the process
    is still running `grace` seconds later, it deletes the run and kills the process.
    """
    kwargs.setdefault("ttl", PROCESS_TTL)
    held_lease = lease(label, cap, pid=os.getpid(), **kwargs)
    _PROCESS_LEASES.append(held_lease)
    atexit.register(held_lease.release)

    def watch():
        record = held_lease.base / f"{held_lease.name}.lease.json"
        while record.exists():
            if held_lease.used() > held_lease.cap:
                print(f"scratch: {held_lease.path} passed its {held_lease.cap}-byte cap; stopping", file=sys.stderr)
                os.kill(os.getpid(), signal.SIGINT)  # a real signal wakes a blocked main; interrupt_main() does not
                time.sleep(grace)
                held_lease.release()
                os.kill(os.getpid(), signal.SIGKILL)  # SIGINT was ignored or caught
            time.sleep(interval)

    threading.Thread(target=watch, daemon=True, name="scratch-cap").start()
    return held_lease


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
        return {"root": str(base), "total_cap": total_cap(), "used": 0, "runs": [], "suspect_records": []}
    now = time.time()
    records, suspect = _records(base)
    runs = [{"name": n, **r, "live": _live(r, now), "used": size(base / n)} for n, r in records.items()]
    return {"root": str(base), "total_cap": total_cap(), "used": size(base), "runs": runs,
            "unowned": _unmanaged(base, records), "suspect_records": suspect}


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
