"""r18 fixture: the r16 track page (Needs you cards of all seven kinds, the three Keeping an eye on rows) with a bead board on
the project and bead ids where a card or row is clearly linked: an ask fence's beads: line (39231), an option (39223, 39299), the
evidence section (39019), a watch fence's beads: line (Android open testing) and an update's words (Why UAT runs).
The board link is a stand-in (board.example.test): nothing reads it. Ids follow FastLane Drive's form."""

from __future__ import annotations

import json
from pathlib import Path

from r16_watch_fixture import make as make_watch

BOARD = {"url": "https://board.example.test/p/fld", "project": "fld-fixture", "label": "Beads", "prefix": "FLD"}
PILLS = {39223: ["FLD-2ev1"], 39231: ["FLD-1aiv.6"], 39299: ["FLD-x25.1"], 39019: ["FLD-9exh"]}
ROWS = {"Android open testing": ["FLD-1aiv.7", "FLD-1aiv.9"], "Why UAT runs on merges that change nothing it checks": ["FLD-5yq2"],
        "Store release requirements, iPhone and Android": []}


def make(root: Path) -> Path:
    page = make_watch(root)
    (page / "project.json").write_text(json.dumps({"board": BOARD}))
    f = page / "comments.json"
    c = json.loads(f.read_text())
    for cs in c["anchors"].values():
        for x in cs:
            dr = x["decision_request"]
            if x["number"] == 39223:
                dr["options"][0]["consequence"] += " (FLD-2ev1)"
            elif x["number"] == 39231:
                dr["context"] = "Tested on today's app first. beads: FLD-1aiv.6"
            elif x["number"] == 39299:
                dr["options"][0]["consequence"] += "; closes FLD-x25.1"
    f.write_text(json.dumps(c))
    for name in ("versions/v1.html", "current.html"):
        h = page / name
        h.write_text(h.read_text().replace("The agent's notes on server speed.", "The agent's notes on server speed. Tracked as FLD-9exh."))
    src = page / "source" / "v1.md"
    s = src.read_text()
    s = s.replace("status: Waiting on you\n", "status: Waiting on you\nbeads: FLD-1aiv.7, FLD-1aiv.9\n", 1)
    s = s.replace("marks a server merge as tested even when no product test ran.", "marks a server merge as tested even when no product test ran (FLD-5yq2).")
    src.write_text(s)
    return page
