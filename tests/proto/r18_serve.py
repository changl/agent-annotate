"""Serve the r18 fixture (r18_fixture.py) for shots: the r16 track page with a stand-in bead board and bead ids.

    PYTHONPATH=src python tests/proto/r18_serve.py <sandbox dir> <port 18700-18799>
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from r16_serve import env, start, still_running  # noqa: E402

if __name__ == "__main__":
    box, port = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    env(box)
    from r18_fixture import make

    from agent_annotate.proto_data import questions
    questions._beads = lambda ids, page_dir: {}  # the stand-in board is never read
    page = make(box)
    still_running(setattr)
    start(page, port, box)
    print(f"http://127.0.0.1:{port}/  page {page}", flush=True)
    threading.Event().wait()
