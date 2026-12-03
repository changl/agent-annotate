"""Count the cards and Keeping an eye on rows that would get a bead pill on a page copy (r18, his #182). Reads only:
the board read is skipped, so nothing is written beside the copy.

    PYTHONPATH=src python tests/proto/r18_count_pills.py <page dir> [<page dir> ...]
"""

import sys
from pathlib import Path

from agent_annotate.proto_data import bead_links, questions, watch

questions._beads = lambda ids, page_dir: {}  # no board read, no snapshot written

for d in map(Path, sys.argv[1:]):
    got = questions.build(d)
    qs = got["questions"]
    waiting = [q for q in qs if not (q["closed"] or q["later"] or q["sent"] or q.get("held") or q.get("decided"))]
    rows = watch.build(d, st={"marks": {}, "seen": {}, "shown": {}})["rows"]
    print(f"{d.name}: board {'yes' if bead_links.board(d) else 'none'}; "
          f"{sum(bool(q['beads']) for q in waiting)} of {len(waiting)} waiting cards get a pill "
          f"({sum(len(q['beads']) for q in waiting)} pills, most on one card {max([len(q['beads']) for q in waiting] or [0])}); "
          f"{sum(bool(q['beads']) for q in qs)} of {len(qs)} cards in this version; "
          f"{sum(bool(r['beads']) for r in rows)} of {len(rows)} watch rows")
    for q in waiting:
        if q["beads"]:
            print(f"  #{q['n']} {q['prompt'][:70]!r}: {', '.join(q['beads'])}")
