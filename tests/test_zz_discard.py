"""Scratch: one card on 484f494, a reply-made answer replaced by a choice before Send."""
import json

from test_version_ready import _card, _reviewer_post, round_server  # noqa: F401


def test_replace(round_server):  # noqa: F811
    directory, httpd = round_server
    card = dict(_card(), id="q1", version="v1", author="agent:test", status="addressed_by_agent", response_text="Done so far.")
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"d:q1": [card]}, "archived": {}}))
    _reviewer_post(httpd, "/api/comments/q1/reply", {"text": "Old word answer"})
    (stored,) = json.loads((directory / "comments.json").read_text())["anchors"]["d:q1"]
    print("MADE", stored["decision"])
    _reviewer_post(httpd, "/api/comments/q1/decision", {"verdict": "select", "option_id": "yes", "text": "New choice"})
    _reviewer_post(httpd, "/api/rounds/submit")
    print("SENT", [a["text"] for line in (directory / "rounds.ndjson").read_text().splitlines() for a in json.loads(line)["answers"]])
