"""P7c: a reload after an agent's note does not wait on Reference's and Pages & links' pooled builds when the note is not one
they show (prebuilt.source by each area's notes rule, history.notes_stamp). Gate G8: reload within classic + 10%."""
import json
import sys
import threading
import time
import types

from agent_annotate.proto_data import history, links, prebuilt, reference

AGENT = {"id": "a1", "author": "agent:x", "text": "Done."}


def test_a_note_an_area_never_shows_does_not_hold_its_whole_read(tmp_path, monkeypatch):
    page = tmp_path / "reviews" / "fld"
    page.mkdir(parents=True)
    (page / "comments.json").write_text(json.dumps({"anchors": {}}))
    gate, calls = threading.Event(), []

    def build(area, d, viewer):
        calls.append(1)
        if len(calls) > 1:
            assert gate.wait(20)  # the worker is busy: a read that waits on it shows here
        return json.dumps({"n": len(calls)}).encode()
    mod = types.ModuleType("agent_annotate.proto_data.notearea")
    mod.matters = lambda a, c: a.startswith("ref:")
    monkeypatch.setitem(sys.modules, mod.__name__, mod)
    for name in ("_runs", "_last", "_kept", "_saved", "_sums"):
        monkeypatch.setattr(prebuilt, name, {})
    monkeypatch.setattr(history, "_notes", {})
    whole = lambda: json.loads(prebuilt.get("notearea", page, None, True, build))["n"]
    assert whole() == 1
    (page / "comments.json").write_text(json.dumps({"anchors": {"s:1": [AGENT]}}))
    t = time.monotonic()
    assert whole() == 1 and time.monotonic() - t < 5  # an agent's note on a section: the last build, at once
    (page / "comments.json").write_text(json.dumps({"anchors": {"s:1": [AGENT], "ref:x": [{**AGENT, "id": "a2"}]}}))
    threading.Timer(0.2, gate.set).start()
    assert whole() > 1  # a note it shows: the whole read waits for a newer build


def test_each_areas_rule_keeps_what_it_shows():
    reviewer = {"id": "r1", "author": "r@example.test", "author_name": "R"}
    for area in (links, reference):
        assert not area.matters("s:1", AGENT)
        assert area.matters("s:1", reviewer) and area.matters("s:1", {**AGENT, "status": "deleted"})
        assert area.matters("doc:kept-a~p~3", AGENT)
    assert reference.matters("ref:x", AGENT) and reference.matters("chk:1", AGENT) and reference.matters("copy:b1", AGENT)
    assert reference.matters("s:1", {**AGENT, "category": "plans"}) and reference.matters("s:1", {**AGENT, "category": "findings"})
    assert not links.matters("ref:x", AGENT)


def test_the_digest_is_the_same_in_every_process(tmp_path, monkeypatch):
    """The kept build's record (another process's) still answers at once after a restart."""
    d = tmp_path / "page"
    d.mkdir()
    (d / "comments.json").write_text(json.dumps({"anchors": {"s:1": [AGENT], "ref:x": [{**AGENT, "id": "a2"}]}}))
    first = history.notes_stamp(d, "reference", reference.matters)
    monkeypatch.setattr(history, "_notes", {})
    assert history.notes_stamp(d, "reference", reference.matters) == first
