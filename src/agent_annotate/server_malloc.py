"""3ifq: start a page server's process with macOS malloc's large-block cache off.

macOS malloc keeps freed multi-MB blocks (whole-store JSON, its gzip, archive parses) resident, and a store that grows
by an item each write rarely fits the blocks it kept: FLD's server grew ~85 MiB per agent note, to ~1.9 GB. libmalloc
reads MallocLargeCache only at exec, so a process about to host a server re-execs itself once with the cache off, then
drops the setting so programs it runs (git, Orca, security, bd) get main's environment. A value the caller sets wins
and passes on as before.

Call it first in a program's __main__ (sync_server, and the developer tools that host a server in their own process),
never at import: importing agent_annotate must not re-exec the importer.
"""

import os
import sys

_MARK = "AGENT_ANNOTATE_MALLOC_DEFAULT"


def use_server_allocator() -> None:
    if sys.platform != "darwin" or not sys.executable:
        return
    # The re-exec keeps the pid, so only a marker naming this process beside the 0 it set is ours; a stale or
    # inherited one (even with a reused pid) never discards a caller's own MallocLargeCache.
    if os.environ.pop(_MARK, None) == str(os.getpid()) and os.environ.get("MallocLargeCache") == "0":
        os.environ.pop("MallocLargeCache", None)
        return
    if "MallocLargeCache" in os.environ:
        return
    try:
        os.execve(sys.executable, sys.orig_argv, {**os.environ, "MallocLargeCache": "0", _MARK: str(os.getpid())})
    except OSError as error:
        print(f"agent-annotate: re-exec failed ({error}); starting with macOS malloc's large-block cache on",
              file=sys.stderr)
