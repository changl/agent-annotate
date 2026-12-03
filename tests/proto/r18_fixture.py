"""r18 fixture: the r16 track page (Needs you cards of all seven kinds, the three milestones) with a bead board on the project
and bead ids where a card is clearly linked: an ask fence's beads: line (39231), an option (39223, 39299) and the evidence
section (39019). A milestone's pill is its own bead (P4: main's Milestones). The board link is a stand-in (board.example.test):
nothing reads it; the caller points ANNOTATE_BD at the fixture's fake bd. Ids follow FastLane Drive's form."""

from __future__ import annotations

import json
from pathlib import Path

from r16_watch_fixture import make as make_watch

BOARD = {"url": "https://board.example.test/p/fld", "project": "fld-fixture", "label": "Beads", "prefix": "FLD"}
PILLS = {39223: ["FLD-2ev1"], 39231: ["FLD-1aiv.6"], 39299: ["FLD-x25.1"], 39019: ["FLD-9exh"]}
ROWS = {"Android open testing": ["FLD-26f6j"], "Store release requirements, iPhone and Android": ["FLD-hwkj"],
        "Why UAT runs on merges that change nothing it checks": ["FLD-7jl3z"]}


def make(root: Path) -> Path:
    page = make_watch(root)
    from agent_annotate.project_state import save_project
    save_project(page, {"modules": [], "board": BOARD})  # main reads it too: api/board carries the milestones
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
    return page
