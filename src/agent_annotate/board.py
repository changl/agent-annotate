"""The project's issue board link and its counts, for the page header.

The count is `bd ready --json` without epics, as the board's Ready column
shows it; the header's summary adds Backlog, In progress and Blocked. It
runs in the board's directory: `board.dir` when the agent set one, else the path Bead Me Up Scotty lists for the board project
(GET <ANNOTATE_BOARD_API>/api/projects). `bd` can take seconds, so a request
never waits for it: it gets the cached count (None until the first one lands)
and a stale entry is refreshed on a background thread.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

CACHE_SECONDS = 60
_cache: dict[tuple[str, str], dict] = {}
_refreshing: set[tuple[str, str]] = set()
_lock = threading.Lock()


def _board_api() -> str:
    return os.environ.get("ANNOTATE_BOARD_API", "http://127.0.0.1:3737").rstrip("/")


def _listed_dir(project: str) -> str | None:
    with urllib.request.urlopen(_board_api() + "/api/projects", timeout=5) as response:
        data = json.load(response)
    for entry in data.get("projects", []):
        if entry.get("id") == project and isinstance(entry.get("path"), str):
            return entry["path"]
    return None


def _bd(executable: str, directory: str, *args: str) -> list | None:
    result = subprocess.run(
        [executable, "-C", directory, *args, "--json", "--readonly"],
        capture_output=True, text=True, timeout=60, cwd=Path.home(),
    )
    if result.returncode != 0:
        return None
    rows = json.loads(result.stdout)
    return rows if isinstance(rows, list) else None


def _where(board: dict) -> tuple[str | None, str | None]:
    directory = board.get("dir") or _listed_dir(board["project"])
    executable = os.environ.get("ANNOTATE_BD") or shutil.which("bd")
    if not directory or not executable or not os.path.isdir(directory):
        return None, None
    return executable, directory


_KEEP = ("id", "title", "status", "created_at", "closed_at")


def read_beads(board: dict, beads: list[str]) -> dict | None:
    """{bead: {status, title, kids: [{id, title, status, created_at, closed_at}]}} for each bead
    on the board, its direct children read with bd (Milestones); None when bd cannot be read."""
    executable, directory = _where(board)
    if not executable:
        return None
    own = _bd(executable, directory, "list", "--id", ",".join(beads), "--all", "--flat", "--brief", "-n", "0")
    if own is None:
        return None
    out = {}
    for row in own:
        if row.get("id") in beads:
            kids = _bd(executable, directory, "list", "--parent", row["id"], "--all", "--flat", "--brief", "-n", "0")
            out[row["id"]] = {"status": row.get("status"), "title": row.get("title"),
                              "kids": [{k: kid.get(k) for k in _KEEP} for kid in kids or []]}
    return out


def _refresh_beads(key: tuple, board: dict, beads: list[str]) -> None:
    try:
        got = read_beads(board, beads)
    except (OSError, ValueError, subprocess.SubprocessError):
        got = None
    with _lock:
        _cache[key] = {"beads": got, "at": time.monotonic()}
        _refreshing.discard(key)


def bead_progress(board: dict, beads: list[str]) -> dict | None:
    """read_beads from the cache; a stale entry is read again in the background, so it never waits."""
    key = ("beads", board["project"], board.get("dir") or "", *sorted(beads))
    with _lock:
        entry = _cache.get(key)
        if (not entry or time.monotonic() - entry["at"] > CACHE_SECONDS) and key not in _refreshing:
            _refreshing.add(key)
            threading.Thread(target=_refresh_beads, args=(key, dict(board), list(beads)), daemon=True).start()
    return entry["beads"] if entry else None


def board_counts(board: dict) -> dict | None:
    """{ready, backlog, in_progress, blocked} without epics; None when bd cannot be read.

    Ready is `bd ready`, as the board's Ready column shows it. Every other
    open item is In progress, Blocked (its stored status, or `bd blocked`), or
    else Backlog. The summary keys are left out when `bd list` fails.
    """
    executable, directory = _where(board)
    if not executable:
        return None
    ready = _bd(executable, directory, "ready", "--brief", "-n", "0", "--exclude-type", "epic")
    if ready is None:
        return None
    out = {"ready": len(ready)}
    rows = _bd(executable, directory, "list", "--brief", "--flat", "-n", "0", "--exclude-type", "epic",
               "--status", "open,in_progress,blocked,deferred")
    if rows is None:
        return out
    ready_ids = {r.get("id") for r in ready}
    held = {r.get("id") for r in _bd(executable, directory, "blocked") or []}
    out.update(backlog=0, in_progress=0, blocked=0)
    for row in rows:
        if row.get("id") in ready_ids:
            continue
        status = row.get("status")
        key = "in_progress" if status == "in_progress" else "blocked" if status == "blocked" or row.get("id") in held else "backlog"
        out[key] += 1
    return out


def _refresh(key: tuple[str, str], board: dict) -> None:
    try:
        counts = board_counts(board)
    except (OSError, ValueError, subprocess.SubprocessError):
        counts = None
    with _lock:
        _cache[key] = {"ready": counts["ready"] if counts else None, "counts": counts, "at": time.monotonic(),
                       "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
        _refreshing.discard(key)


def board_status(board: dict | None) -> dict:
    """{board: {url, project, label, prefix} | None, ready, counts, checked_at}; never blocks on bd."""
    if not board:
        return {"board": None, "ready": None, "counts": None, "checked_at": None}
    key = (board["project"], board.get("dir") or "")
    with _lock:
        entry = _cache.get(key)
        if (not entry or time.monotonic() - entry["at"] > CACHE_SECONDS) and key not in _refreshing:
            _refreshing.add(key)
            threading.Thread(target=_refresh, args=(key, dict(board)), daemon=True).start()
    public = {k: board[k] for k in ("url", "project", "label", "prefix") if k in board}
    return {"board": public, "ready": entry["ready"] if entry else None,
            "counts": entry["counts"] if entry else None,
            "checked_at": entry["checked_at"] if entry else None}
