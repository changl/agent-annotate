"""P3: the new view works for any registered page, read only from main's records; no project, folder or Mac is named in the data code."""
import json
from pathlib import Path

from p3_fixture import name_pages

from agent_annotate import proto_data
from agent_annotate.proto_data import running as R

SRC = Path(proto_data.__file__).resolve().parent


def test_the_data_code_names_no_mac_folder_and_no_project():
    hits = [f"{f.name}:{i}" for f in sorted(SRC.glob("*.py")) for i, line in enumerate(f.read_text().splitlines(), 1)
            if "/Users/" in line or "FastLane" in line]
    assert hits == []


def _shop(tmp_path, register):
    """A small shop's page: one question, one note, a published version, a sibling page and a kept document; no board."""
    root = tmp_path / "shop"
    page, sib, doc = root / "reviews" / "shop-plan", root / "reviews" / "shop-copy", root / "reviews" / "launch-notes"
    for d in (page / "versions", sib, doc / "versions"):
        d.mkdir(parents=True)
    q = {"id": "c1", "number": 1, "version": "v1", "anchor_id": "d:q1", "author": "agent:x", "status": "open", "text": "Price at 20?",
         "decision_request": {"prompt": "Price at 20? See SHP-a1", "options": [{"id": "a", "label": "Yes"}]}}
    (page / "versions" / "v1.html").write_text('<section data-anchor-id="s:a"><h2>Plan</h2><p data-anchor-id="s:a:p">SHP-a1 first</p></section>')
    (page / "comments.json").write_text(json.dumps({"schema_version": 2, "archived": {}, "anchors": {"d:q1": [q]}}))
    (page / "current.meta.json").write_text(json.dumps({"name": "Shop plan", "current": "v1", "ui": "next",
                                                        "history": [{"version": "v1", "ts": "2026-11-30T10:00:00Z"}]}))
    (sib / "current.meta.json").write_text(json.dumps({"name": "Shop copy", "history": [{"version": "v1"}]}))
    (doc / "versions" / "v1.html").write_text("<h1>Launch notes</h1><p>Open on Monday</p>")
    (doc / "current.meta.json").write_text(json.dumps({"name": "Launch notes", "history": [{"version": "v1", "ts": "2026-11-29T00:00:00Z"}]}))
    me = register(page, "shop", url="https://h.test/annotate/reviews/shop-plan/")
    register(sib, "shop", url="https://h.test/annotate/reviews/shop-copy/")
    register(doc, "shop", url="https://h.test/annotate/reviews/launch-notes/")
    name_pages(page, kept=[("Launch notes", "https://h.test/annotate/reviews/launch-notes/"), ("Storefront", "https://shop.test/")])
    return page, me


def _still(monkeypatch):
    """No live Orca record, Windmill, Mac, transcript, board or repository is read here."""
    for name, value in (("workers", lambda rx=None: {}), ("jobs", lambda: []), ("machine_load", lambda: {}),
                        ("hours", lambda code, now=None: [0] * 24), ("orca_history", lambda: ({}, "")), ("sessions", lambda: {})):
        monkeypatch.setattr(R, name, value)

    def never(*a, **k):
        raise AssertionError("no board or repository may be read")
    monkeypatch.setattr(R, "run_json", never)


def test_a_page_of_any_project_builds_every_tab(tmp_path, monkeypatch, register):
    page, me = _shop(tmp_path, register)
    _still(monkeypatch)
    built = {a: proto_data.build(a, page) for a in ("frame", "questions", "reference", "history", "links")}
    built["running"] = R._compute(page)
    text = json.dumps(built)
    assert "FastLane" not in text and "FLD" not in text and "fld" not in text.lower().replace("fold", "")

    projects = built["frame"]["projects"]
    assert projects[0]["this"] and projects[0]["name"] == "Shop plan" and projects[0]["code"] == me and built["frame"]["waiting"] == 1
    assert {p["name"] for p in projects[1:]} == {"Shop copy", "Launch notes"}
    q = built["questions"]
    assert [x["n"] for x in q["questions"]] == [1] and q["beads"] == {} and q["board"] == "" and q["questions"][0]["beads"] == []
    assert built["reference"]["beads"] == {} and built["reference"]["flows"] == []
    assert built["running"]["board"]["none"].startswith("Shop plan has no task board") and built["running"]["prs"] == []
    assert built["running"]["proj"] == me and built["running"]["an"]["usage"] == []
    ln = built["links"]
    assert [p["name"] for p in ln["pages"]] == ["Shop copy"]  # its own project's other page; the kept one sits under kept
    assert [d["t"] for d in ln["kept"]] == ["Launch notes"] and [x["name"] for x in ln["links"]] == ["Launch notes", "Storefront"]
    assert built["history"]

