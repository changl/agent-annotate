import pytest


@pytest.fixture(autouse=True)
def _no_live_records(monkeypatch, tmp_path_factory):
    """No test reads this Mac's page registry, projects.toml or board app: each page's project comes from main's records
    (proto_data.project), which a test fills itself. The prototype's saves are allowed under the test's sandbox (published.guard)."""
    from agent_annotate import cli
    from agent_annotate.proto_data import frame, project
    monkeypatch.setattr(frame, "_cache", {})  # every registered page's row, cached a minute: each test's registry is its own
    monkeypatch.setattr(cli, "_registry_entries", lambda: [])
    monkeypatch.setattr(cli, "_load_projects_toml", lambda: {})
    monkeypatch.setenv("ANNOTATE_BOARD_API", "http://127.0.0.1:9")
    monkeypatch.setenv("ANNOTATE_PROTO_ROOT", str(tmp_path_factory.getbasetemp()))
    project._reg.clear()
    yield
    project._reg.clear()


@pytest.fixture
def register(monkeypatch):
    """register(folder, project="proj", slug=None, **record) puts a page in the test's registry; it returns the page's key."""
    from pathlib import Path

    from agent_annotate import cli
    from agent_annotate.proto_data import project
    rows = []
    monkeypatch.setattr(cli, "_registry_entries", lambda: list(rows))

    def add(folder, proj="proj", slug=None, **record):
        rows.append((proj, slug or Path(folder).name, {"slug_dir": str(folder), **record}))
        project._reg.clear()
        return project.key(proj, slug or Path(folder).name)
    return add
