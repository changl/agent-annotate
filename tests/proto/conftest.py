import importlib

import pytest

# FastLane Drive's real folders, as proto_data names them (P3 replaces them with each project's own): no test reads them,
# so the suite runs the same on the CI runner as on this Mac.
_FLD = {"reference": ("FLD_DIR", "WM_FLOWS"), "questions": ("BOARD",), "links": ("FLD_DIR", "LOAD_TEST", "ROADMAP")}


@pytest.fixture(autouse=True)
def _no_live_publications(monkeypatch, tmp_path_factory):
    """The kept documents' own note stores (proto_data.published) are live pages: a test reads its own copies only, and the
    prototype's saves are allowed under the test's sandbox (published.guard). No test reads this Mac's FastLane Drive folders."""
    from agent_annotate.proto_data import links
    gone = tmp_path_factory.mktemp("no-publication")
    monkeypatch.setattr(links, "MEETING", gone / "meeting")
    monkeypatch.setattr(links, "USAGE_AUDIT", gone / "usage" / "current.html")
    monkeypatch.setenv("ANNOTATE_PROTO_ROOT", str(tmp_path_factory.getbasetemp()))
    for mod, names in _FLD.items():
        m = importlib.import_module(f"agent_annotate.proto_data.{mod}")
        for name in names:
            monkeypatch.setattr(m, name, type(getattr(m, name))(gone / "fld" / name))

