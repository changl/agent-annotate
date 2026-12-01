"""Serve the r16 fixture page on 127.0.0.1:<port> (18700-18799 only), every root in a sandbox folder.

    PYTHONPATH=src python tests/proto/r16_serve.py <sandbox dir> <port>
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path


def env(box: Path) -> None:
    """Every state, config, bus and prototype root under the sandbox, before agent_annotate reads them at import."""
    for k, sub in {"ANNOTATE_STATE_DIR": "state", "ANNOTATE_CONFIG_DIR": "config", "ANNOTATE_DATA_DIR": "data",
                   "ANNOTATE_PROTO_ROOT": ".", "ANNOTATE_PROTO_PROJECTS_ROOT": "projects", "ANNOTATE_PROTO_REGISTRY": "registry"}.items():
        (box / sub).mkdir(parents=True, exist_ok=True)
        os.environ[k] = str((box / sub).resolve())


def still_running(setattr) -> None:
    """Fixture: Running's own read asks Orca, the board, gh and the other Macs (20 s+); here it is a small still feed.
    `setattr`: pytest's monkeypatch.setattr in a test, so it is undone after; the builtin in the shot server."""
    from agent_annotate.proto_data import running
    setattr(running, "build", lambda page_dir: {"workers": {}, "jobs": [], "board": {"tasks": [], "beads": {}, "waiting": [], "groups": [], "ready": 0}, "prs": []})
    setattr(running, "stamp", lambda page_dir: ("fixture",))


def start(page: Path, port: int, box: Path):
    from agent_annotate.sync_server import ReviewHTTPServer, make_handler
    assert port == 0 or 18700 <= port <= 18799, "test servers use 18700-18799 only"
    handler = make_handler(page, slug=page.name, bus_dir=box / "bus", local_author="member@example.com", local_author_name="You")
    httpd = ReviewHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


if __name__ == "__main__":
    box, port = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    env(box)
    sys.path.insert(0, str(Path(__file__).parent))
    from r16_fixture import make
    page = make(box)
    still_running(setattr)
    httpd = start(page, port, box)
    print(f"http://127.0.0.1:{port}/  page {page}", flush=True)
    threading.Event().wait()
