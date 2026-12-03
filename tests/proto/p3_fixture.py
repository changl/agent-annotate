"""P3 test helper: a page whose own project.json names a board."""


def give_board(monkeypatch, page, where, prefix="FLD"):
    """The page's project.json names a board with this id prefix, found at `where` (as main's board discovery finds it)."""
    import json

    from agent_annotate.proto_data import project
    (page / "project.json").write_text(json.dumps({"schema_version": 1, "modules": [], "board": {
        "url": "https://board.test/", "project": "proj", "prefix": prefix}}))
    monkeypatch.setattr(project, "board", lambda d: where)


def name_pages(page, tabs=(), kept=(), board=None):
    """The page's project.json: Reference tabs [(id, label, url)] and a links module [(label, url)], as an agent publishes them."""
    import json
    data = {"schema_version": 1, "tabs": [{"id": i, "label": t, "url": u} for i, t, u in tabs],
            "modules": [{"id": "links", "title": "Links", "kind": "links", "items": [{"label": t, "url": u} for t, u in kept]}]}
    if board:
        data["board"] = board
    page.mkdir(parents=True, exist_ok=True)
    (page / "project.json").write_text(json.dumps(data))
