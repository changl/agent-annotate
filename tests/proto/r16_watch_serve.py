"""Serve the r16 track fixture (r16_watch_fixture.py) for shots: r16_serve.py with Milestones rows.

    PYTHONPATH=src python tests/proto/r16_watch_serve.py <sandbox dir> <port 18700-18799>
"""

import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))  # milestone_beads
from r16_serve import env, start, still_running  # noqa: E402

if __name__ == "__main__":
    box, port = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    env(box)
    from r16_watch_fixture import make
    page = make(box)
    os.environ["ANNOTATE_BD"] = str(page.parent / "bd")
    still_running(setattr)
    start(page, port, box)
    print(f"http://127.0.0.1:{port}/  page {page}", flush=True)
    threading.Event().wait()
