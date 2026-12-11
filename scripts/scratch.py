"""Capped scratch space for page copies (benches, perf runs, reviews).

Why: hand-made copies of a 3.4 GB page under /private/tmp/polldelta reached
97 GiB and filled the M1 Max. Every copy now goes through a lease here:

- one root (ANNOTATE_SCRATCH_ROOT, default /private/tmp/agent-annotate-scratch),
- a per-run cap: a copy that would pass it stops before the file that would
  break it; a run that grows past it later is revoked (deleted),
- a total cap: a lease is admitted only if every live lease's cap plus its own
  fits, so the root can never hold more than the total,
- states leased -> released -> deleting -> gone, every change under root/.lock.
  Releasing deletes at once; a crash mid-delete leaves a "deleting" record the
  next lease finishes. A lease whose owner pid died, or whose ttl passed, is
  reclaimed the same way. Nothing outside root, and no root entry without a
  lease record, is ever deleted.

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
import os
import re
import secrets
import shutil
import signal
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

GIB = 1024 ** 3
DEFAULT_ROOT = Path("/private/tmp/agent-annotate-scratch" if sys.platform == "darwin" else "/tmp/agent-annotate-scratch")
DEFAULT_RUN_CAP = 6 * GIB     # one FLD page copy (3.4 GB) plus server growth
DEFAULT_TOTAL_CAP = 20 * GIB  # three such runs; keeps the M1 Max above its 40 GB floor
DEFAULT_TTL = 4 * 3600        # shell leases have no live owner pid


class ScratchError(RuntimeError):
    pass


class CapExceeded(ScratchError):
    pass


def root() -> Path:
    return Path(os.environ.get("ANNOTATE_SCRATCH_ROOT") or DEFAULT_ROOT)


def total_cap() -> int:
    return int(os.environ.get("ANNOTATE_SCRATCH_TOTAL_CAP") or DEFAULT_TOTAL_CAP)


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


@contextmanager
def _locked(base: Path):
    base.mkdir(parents=True, exist_ok=True)
    with open(base / ".lock", "a") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield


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


def _records(base: Path) -> dict[str, dict]:
    out = {}
    for record in base.glob("*.lease.json"):
        name = record.name[: -len(".lease.json")]
        if not name or name.startswith("."):  # "" would name the root itself
            continue
        try:
            out[name] = json.loads(record.read_text())
        except (OSError, ValueError):
            out[name] = {"state": "deleting"}  # torn write: treat as dead
    return out


def _write(base: Path, name: str, record: dict) -> None:
    tmp = base / f".{name}.lease.tmp"
    tmp.write_text(json.dumps(record))
    os.replace(tmp, base / f"{name}.lease.json")


def _delete(base: Path, name: str, record: dict) -> int:
    """Mark deleting, remove the run dir, then the record. Caller holds the lock."""
    if record.get("state") != "deleting":
        record = {**record, "state": "deleting"}
        _write(base, name, record)
    run = base / name
    freed = size(run) if run.is_dir() and not run.is_symlink() else 0
    if run.is_symlink():
        run.unlink()
    elif run.exists():
        shutil.rmtree(run)
    (base / f"{name}.lease.json").unlink(missing_ok=True)
    return freed


def _live(record: dict, now: float) -> bool:
    if record.get("state") != "leased":
        return False
    if record.get("expires_at") and record["expires_at"] < now:
        return False
    return record.get("pid") is None or _alive(record["pid"])


def _reclaim_locked(base: Path) -> list[dict]:
    """Delete released, deleting, dead, expired and over-cap leases. Caller holds the lock."""
    now, done = time.time(), []
    for name, record in _records(base).items():
        if _live(record, now):
            used = size(base / name)
            if used <= record["cap"]:
                continue
            reason = f"over its cap ({used} > {record['cap']} bytes)"
        else:
            reason = record.get("state", "unknown") if record.get("state") != "leased" else "owner gone or ttl passed"
        done.append({"name": name, "reason": reason, "freed": _delete(base, name, record)})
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
        """shutil.copytree into the run; stops before the first file that would pass the cap."""
        budget = [self.cap - self.used()]

        def copy(src, dst):
            nbytes = os.stat(src).st_size
            if nbytes > budget[0]:
                raise CapExceeded(f"copying {source} into {self.path} would pass the {self.cap}-byte run cap")
            budget[0] -= nbytes
            return shutil.copy2(src, dst)

        target = self.path / dest
        # CapExceeded is not an OSError, so copytree stops at once instead of collecting it.
        shutil.copytree(source, target, copy_function=copy, **kwargs)
        return target

    def release(self) -> int:
        """leased -> released -> deleting -> gone, under the lock. Returns bytes freed."""
        with _locked(self.base):
            record = _records(self.base).get(self.name)
            if record is None:
                return 0
            record["state"] = "released"
            _write(self.base, self.name, record)
            return _delete(self.base, self.name, record)


def lease(label: str, cap: int = DEFAULT_RUN_CAP, *, pid: int | None = None, ttl: float | None = None,
          base: Path | None = None, total: int | None = None) -> Lease:
    """Admit a run if every live lease's cap plus this one fits the total cap."""
    base = base or root()
    total = total_cap() if total is None else total
    if cap <= 0 or cap > total:
        raise CapExceeded(f"run cap {cap} must be between 1 and the total cap {total}")
    slug = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:40] or "run"
    with _locked(base):
        _reclaim_locked(base)
        now = time.time()
        reserved = sum(r["cap"] for r in _records(base).values() if _live(r, now))
        if reserved + cap > total:
            raise CapExceeded(f"scratch total cap {total} bytes: {reserved} reserved by live runs, {cap} asked")
        name = f"{slug}-{secrets.token_hex(4)}"
        (base / name).mkdir()
        _write(base, name, {"state": "leased", "cap": cap, "pid": pid, "label": label, "created_at": now,
                            "expires_at": now + ttl if ttl else None})
    return Lease(base, name, cap)


def held(run: Path | str) -> Lease:
    """The live lease whose run dir is `run`; for tools that take a destination from the caller."""
    base, run = root().resolve(), Path(run).resolve()
    record = _records(base).get(run.name) if run.parent == base else None
    if not record or not _live(record, time.time()):
        raise ScratchError(f"{run} is not a live scratch run; lease one: python3 scripts/scratch.py lease <label>")
    return Lease(base, run.name, record["cap"])


def lease_for_process(label: str, cap: int = DEFAULT_RUN_CAP, *, interval: float = 2.0, **kwargs) -> Lease:
    """A lease tied to this process: released at exit, reclaimed by the next lease if the process is killed.

    A watchdog checks the run cap every `interval` seconds; on a breach it sends this process
    SIGINT (KeyboardInterrupt in the main thread) and the run is deleted at exit.
    """
    held = lease(label, cap, pid=os.getpid(), **kwargs)
    atexit.register(held.release)

    def watch():
        while held.path.exists():
            if held.used() > held.cap:
                print(f"scratch: {held.path} passed its {held.cap}-byte cap; stopping", file=sys.stderr)
                os.kill(os.getpid(), signal.SIGINT)  # a real signal wakes a blocked main; interrupt_main() does not
                return
            time.sleep(interval)

    threading.Thread(target=watch, daemon=True, name="scratch-cap").start()
    return held


def copy_page(source: Path | str, label: str, cap: int = DEFAULT_RUN_CAP, **copytree_kwargs) -> Path:
    """The bench scripts' page copy: a process lease plus a capped copytree into it."""
    return lease_for_process(label, cap).copytree(source, "page", **copytree_kwargs)


def status(base: Path | None = None) -> dict:
    base = base or root()
    now = time.time()
    runs = [{"name": n, **r, "live": _live(r, now), "used": size(base / n)} for n, r in _records(base).items()]
    return {"root": str(base), "total_cap": total_cap(), "used": size(base) if base.exists() else 0, "runs": runs}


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
            held = lease(args.label, args.cap, ttl=args.ttl)
            if args.copy:
                try:
                    held.copytree(args.copy, "page", ignore=shutil.ignore_patterns("*.lock", "*.log"))
                except BaseException:
                    held.release()
                    raise
            print(held.path)
        elif args.cmd == "release":
            run = args.run.resolve()
            base = root().resolve()
            if run.parent != base:
                raise ScratchError(f"{run} is not a run under {base}")
            print(json.dumps({"freed": Lease(base, run.name, 0).release()}))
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
