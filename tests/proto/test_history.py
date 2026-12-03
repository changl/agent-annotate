"""History data: past answers by version, one "overruled" tag, withdrawn questions, plan revisions; no Send "by" field (P2: words unmasked)."""

import json

from agent_annotate.proto_data import history


def _page(tmp_path, long=False):
    page = tmp_path / ("long" if long else "page")
    (page / "plans" / "roadmap").mkdir(parents=True)
    (page / "plans" / "archive-2026-11-01").mkdir(parents=True)
    (page / "current.meta.json").write_text(json.dumps({"current": "v3", "history": [
        {"version": "v1", "ts": "2026-11-01T10:00:00Z", "label": "First"},
        {"version": "v2", "ts": "2026-11-02T10:00:00Z", "label": "Second, for someone@corp.com"}]}))
    comments = [
        {"id": "c1", "version": "v1", "status": "open", "author": "agent:claude", "text": "q1",
         "decision_request": {"prompt": "Ship it?"}, "replies": [{"author": "agent:claude", "text": "This was superseded by the new plan."}]},
        {"id": "c2", "version": "v2", "status": "resolved", "author": "agent:claude", "text": "q2",
         "decision": {"verdict": "select", "catalog_conflict": {"plan": "x"}}},
        {"id": "c3", "version": "v2", "status": "open", "author": "agent:claude", "text": "q3",
         "withdrawn": {"reason": "not asked again", "ts": "2026-11-02T11:00:00Z", "decision_request": {"prompt": "Old question?"}}},
        # one question asked in v1, carried to v3 and waiting; one answered in v3; one left for later
        {"id": "c4", "version": "v1", "status": "open", "author": "agent:claude", "number": 7, "decision_request": {"prompt": "Who drives?"}},
        {"id": "c5", "version": "v3", "status": "open", "author": "agent:claude", "number": 7, "origin_id": "c4", "decision_request": {"prompt": "Who drives?"}},
        {"id": "c6", "version": "v3", "status": "open", "author": "agent:claude", "number": 8, "decision_request": {"prompt": "Done?"},
         "decision": {"verdict": "select", "text": "Yes"}},
        {"id": "c7", "version": "v3", "status": "open", "author": "agent:claude", "number": 9, "decision_request": {"prompt": "Later?"}, "answer_later": True},
    ]
    (page / "comments.json").write_text(json.dumps({"anchors": {"a": comments}, "archived": {}}))
    rounds = [
        {"id": "r1", "ts": "2026-11-01T12:00:00Z", "version": "v1", "by": "me@gmail.com", "answers": [
            {"comment_id": "c1", "number": 101, "prompt": "Ship it?", "text": "Yes\nmore words" + (" word" * 80 + " end." if long else ""), "ts": "2026-11-01T11:59:00Z"},
            {"comment_id": "c1", "number": 101, "prompt": "Ship it?", "text": "Yes"}]},
        {"id": "r2", "ts": "2026-11-02T12:00:00Z", "version": "v2", "delivery": "acknowledged", "answers": [
            {"comment_id": "c2", "number": 102, "prompt": "Pick?", "verdict": "select", "text": "B, mail me@gmail.com"}]},
    ]
    (page / "rounds.ndjson").write_text("\n".join(json.dumps(r) for r in rounds) + '\n{"id": "cut sho')
    (page / "plans" / "roadmap" / "meta.json").write_text(json.dumps({"title": "Roadmap", "history": [
        {"version": "v1", "ts": "2026-11-01T00:00:00Z", "label": "start"}, {"version": "v2", "ts": "2026-11-03T00:00:00Z"}]}))
    (page / "plans" / "archive-2026-11-01" / "meta.json").write_text(json.dumps({"title": "Old", "history": [{"version": "v1"}]}))
    return page


def test_history_record(tmp_path):
    d = history.build(_page(tmp_path))
    assert d["count"] == 3 and d["sends"] == 2  # the cut-short last line is skipped
    assert [a["v"] for a in d["answers"]] == ["v2", "v1"]  # newest first; the repeat in one Send listed once
    newest, oldest = d["answers"]
    assert newest["ovr"][0] == "overruled" and oldest["ovr"][0] == "superseded"
    assert oldest["a"] == "Yes more words" and oldest["n"] == 101  # in full, not cut to its first line (audit7 running 3)
    assert oldest["at"] == "2026-11-01T12:00:00Z" and oldest["dl"] == "" and newest["dl"] == "acknowledged"  # the Send's time and delivery (audit7 running 2)
    assert history.build(_page(tmp_path, long=True))["answers"][-1]["a"].endswith("end.")  # a long answer is not cut mid-word
    assert d["versions"]["v2"] == {"t": "2026-11-02", "at": "2026-11-02T10:00:00Z", "note": "Second, for someone@corp.com", "items": 2, "open": 1}
    # an older version jumps to each question waiting now: only c5, first asked in v1 (finding 10)
    assert d["waiting"] == [{"id": "c5", "n": 7, "q": "Who drives?", "from": "v1", "in": ["v1", "v3"]}]
    assert d["withdrawn"] == [{"n": 0, "v": "v2", "t": "2026-11-02", "q": "Old question?", "why": "not asked again"}]
    assert [p["id"] for p in d["plans"]] == ["roadmap"] and len(d["plans"][0]["revs"]) == 2
    text = json.dumps(d)
    assert d["answers"][0]["a"] == "B, mail me@gmail.com" and '"by"' not in text  # P2: his words as written; no Send's sender


def test_overruled_words():
    said = lambda t: history.overruled({"replies": [{"author": "agent:x", "text": t}]})
    assert said("Your pick was overridden by the release.")[0] == "overridden"
    assert said("Done. Replaced by the newer card.")[0] == "replaced"
    assert said("Nothing changed here.") is None
    assert history.overruled({"replies": [{"author": "me@x.com", "text": "superseded"}]}) is None  # only the agent's words count


def test_history_shows_the_questions_per_version_strip():
    """Audit 8 running 3: the mock's compact strip of the newest 40 versions sits over the list with no search; a point takes a note."""
    from pathlib import Path
    s = (Path(history.__file__).resolve().parents[1] / "web/proto/history.js").read_text()
    assert "let html = q ? '' : strip(ctx);" in s and ".slice(-40)" in s and "Questions asked per version" in s
    assert "data-cpt=" in s and "anchor_id: 'chart:' + v" in s  # a point opens a note, saved as the usual note
    assert "'draft:hnote'" in s and "key: 'hnn:' + d.v, group: 'Notes'" in s  # typed, it is a draft in Send
    assert "e.target.id === 'h-nt' && (e.metaKey || e.ctrlKey) && e.key === 'Enter'" in s
