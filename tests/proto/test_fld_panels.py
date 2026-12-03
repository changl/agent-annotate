"""FastLane Drive keeps its panels in the new view, from its own records: Windmill flows and jobs and usage from its
projects.toml table (a page's own sub-table when one project name holds several projects' pages), the document index and
load tests from project.json, the Macs from Orca's saved runtimes. A page whose records name none of these shows none."""
import json
from types import SimpleNamespace

import pytest

from agent_annotate import cli, project_state
from agent_annotate.cli import (
    _load_projects_toml as REAL_LOAD,  # conftest stubs it; this test reads a real file
)
from agent_annotate.proto_data import docs, links, project, reference
from agent_annotate.proto_data import running as R


def _two_pages(tmp_path, register):
    """FLD's page and another project's page, both registered under one project name, as the live registry has them."""
    fld, other = tmp_path / "fld" / "reviews" / "fld-stack", tmp_path / "ui" / "reviews" / "uiux"
    for d in (fld, other):
        d.mkdir(parents=True)
    return fld, register(fld, "reviews"), other, register(other, "reviews")


def _toml(monkeypatch, tmp_path, text):
    f = tmp_path / "projects.toml"
    f.write_text(text)
    monkeypatch.setattr(cli, "PROJECTS_TOML", f)
    monkeypatch.setattr(cli, "_load_projects_toml", REAL_LOAD)


def test_a_pages_own_projects_toml_sub_table_names_its_jobs_and_usage(tmp_path, monkeypatch, register):
    fld, fld_key, other, other_key = _two_pages(tmp_path, register)
    rep = tmp_path / "usage"
    rep.mkdir()
    (rep / "2026-11-19.md").write_text("Total $617.40 across 12,345 requests\n")
    _toml(monkeypatch, tmp_path, f'[reviews]\ntransport = "funnel"\n\n[reviews.fld-stack]\nwindmill = ["f/fld_ops/", "f/sweep/"]\n'
                                 f'usage_reports = "{rep}"\n\n[shop]\nwindmill = ["f/shop/"]\n')
    assert project.config(fld)["windmill"] == ["f/fld_ops/", "f/sweep/"] and project.config(fld)["transport"] == "funnel"
    assert "windmill" not in project.config(other) and "usage_reports" not in project.config(other)
    assert [project.job_owner(p) for p in ("f/sweep/board_checks", "f/fld_ops/x", "f/shop/y", "f/misc/z")] == [fld_key, fld_key, "other", "other"]
    assert [u["usd"] for u in R.usage(fld)] == [617.4] and R.usage(other) == []


def _fake_wmill(calls):
    flow = {"summary": "Hourly board checks", "description": "Checks the board. No AI.", "edited_at": "2026-11-04T02:42:15Z",
            "value": {"modules": [{"id": "a", "summary": "Pick a folder", "value": {"type": "script"}},
                                  {"id": "b", "summary": "", "value": {"type": "branchone", "branches": [{"summary": "If ready", "modules": []}], "default": []}}],
                      "failure_module": {"id": "failure", "summary": "Log it", "value": {"type": "script"}}}}
    answers = {("flow", "list"): [{"path": "f/sweep/board_checks"}, {"path": "f/sweep/old", "archived": True}, {"path": "f/other/x"}],
               ("schedule", "list"): [{"script_path": "f/sweep/board_checks", "schedule": "0 5 * * * *", "timezone": "UTC", "enabled": True, "is_flow": True}],
               ("flow", "get", "f/sweep/board_checks"): flow,
               ("job", "list", "--script-path", "f/sweep/board_checks", "--limit", "6"): [{"id": "j2"}, {"id": "j1"}],
               ("job", "get", "j2"): {"running": True}, ("job", "get", "j1"): {
                   "completed_at": "x", "started_at": "2026-12-02T10:05:00Z", "success": True, "duration_ms": 4200, "args": {"secret": 1},
                   "flow_status": {"modules": [{"id": "a", "type": "Success"}, {"id": "b", "type": "Success", "branch_chosen": {"type": "branch", "branch": 0}}]}}}
    return lambda *a: calls.append(a) or answers.get(a)


def test_windmill_flows_come_from_the_pages_own_folders(tmp_path, monkeypatch, register):
    fld, _, other, _ = _two_pages(tmp_path, register)
    _toml(monkeypatch, tmp_path, '[reviews.fld-stack]\nwindmill = ["f/sweep/"]\n')
    calls = []
    monkeypatch.setattr(reference, "_wm", _fake_wmill(calls))
    monkeypatch.setattr(reference, "_flows", {})
    assert reference.flows(other) == [] and calls == []  # no folders named: no Windmill read, no section
    (f,) = reference.flows(fld)
    assert (f["id"], f["t"], f["when"], f["what"], f["queued"]) == ("flow:sweep-board_checks", "Hourly board checks", "every hour", "Checks the board. No AI.", 1)
    assert [(s["n"], s["st"]) for s in f["steps"]] == [("Pick a folder", "ok"), ("b", "ok")] and f["steps"][1]["br"][0][2] is True
    assert f["fail"][0]["n"] == "Log it" and f["last"] == {"at": "2026-12-02 10:05", "ok": True, "s": 4}
    assert "secret" not in json.dumps([v for _, v in reference._flows.values()])  # a run's arguments are never kept
    n = len(calls)
    reference.flows(fld)
    assert len(calls) == n  # read at most every FLOWS_TTL


@pytest.mark.parametrize("cron,tz,said", [("0 5 * * * *", "", "every hour"), ("0 1/10 * * * *", "", "every 10 minutes"),
                                           ("0 25 */2 * * *", "UTC", "every 2 hours"), ("0 30 6 * * *", "UTC", "every day at 06:30 UTC"),
                                           ("0 30 5 * * SUN", "", "every Sun at 05:30"), ("0 0 1 1 * *", "", "on schedule 0 0 1 1 * *"), (None, "", "on request")])
def test_schedules_in_words(cron, tz, said):
    assert reference.every(cron, tz) == said


def _docs(tmp_path):
    root = tmp_path / "Project Folder"
    for d in ("planning/ops/k6", "design", "secrets"):
        (root / d).mkdir(parents=True)
    (root / "planning" / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
    (root / "planning" / "plan.md").write_text("# Plan\n\n![a picture](pic.png)\n")
    (root / "design" / "screens.pdf").write_bytes(b"%PDF")
    (root / "secrets" / "keys.md").write_text("never listed")
    (root / "Overview.docx").write_bytes(b"x")
    (root / "planning" / "ops" / "k6" / "summary.json").write_text(json.dumps({"metrics": {
        "http_req_duration{kind:api}": {"med": 898.4, "p(90)": 2344.8, "p(95)": 3134.3, "thresholds": {"p(95)<1000": True}},
        "http_req_duration{kind:web}": {"med": 1091.8, "p(90)": 2460.5, "p(95)": 2631.3}, "vus_max": {"max": 8}}}))
    (root / "planning" / "ops" / "k6" / "report.md").write_text("# Load\n- **p95** was 3.1 s, over the 1 s limit\n- other\n")
    return root


def test_document_index_and_load_test_come_from_project_json(tmp_path, register):
    root, page, bare = _docs(tmp_path), tmp_path / "proj" / "reviews" / "page", tmp_path / "proj" / "reviews" / "bare"
    for p in (page, bare):
        p.mkdir(parents=True)
        (p / "current.meta.json").write_text(json.dumps({"name": "P", "history": []}))
    (page / "project.json").write_text(json.dumps({"schema_version": 1, "modules": [], "documents": {
        "dir": str(root), "folders": ["planning", "design"], "load_tests": ["planning/ops/k6/summary.json", "planning/none.json"]}}))
    d = links.build(page)
    assert sorted((f["g"], f["n"], f["sub"]) for f in d["docs"]["files"]) == [
        ("", "Overview.docx", ""), ("design", "screens.pdf", ""), ("planning", "plan.md", ""), ("planning", "report.md", "ops/k6")]
    assert d["docs"]["groups"] == {"": "Project folder", "design": "Design", "planning": "Planning"}
    assert [f["md"] for f in d["docs"]["files"] if "md" in f] == [1, 1]  # P7b: the text is read when a file opens
    md = docs.build(page)["md"]
    assert sorted(md) == ["planning/ops/k6/report.md", "planning/plan.md"]
    assert "](proto/doc/planning/pic.png" in md["planning/plan.md"]
    assert reference.doc_picture(page, "planning/pic.png") == root / "planning" / "pic.png"
    assert reference.doc_picture(page, "secrets/keys.md") is None and reference.doc_picture(page, "planning/../secrets/keys.md") is None
    (lt,) = [k for k in d["kept"] if k["id"].startswith("load-test")]  # the unreadable summary is left out
    assert lt["sub"] == "k6, 8 virtual users · k6" and lt["chart"]["gate"] == 1000
    assert lt["chart"]["pts"] == [["api median", 898], ["api p90", 2345], ["api p95", 3134], ["web median", 1092], ["web p90", 2460], ["web p95", 2631]]
    assert lt["blocks"] == [["p", "p95 was 3.1 s, over the 1 s limit"]]
    b = links.build(bare)  # no documents record: no index, no load test, no picture
    assert b["docs"]["files"] == [] and b["kept"] == [] and reference.doc_picture(bare, "planning/pic.png") is None


def test_project_json_takes_documents_and_never_sends_its_paths(tmp_path):
    ok = {"schema_version": 1, "modules": [], "documents": {"dir": "/abs/folder", "folders": ["planning"], "load_tests": ["planning/k6/s.json"]}}
    assert project_state.validate_project(ok)["documents"] == ok["documents"]
    for bad in ({"dir": "rel", "folders": []}, {"dir": "/a", "folders": ["../up"]}, {"dir": "/a", "folders": ["a/b"]},
                {"dir": "/a", "folders": [], "load_tests": ["/abs.json"]}, {"dir": "/a"}, {"dir": "/a", "folders": [], "x": 1}):
        with pytest.raises(ValueError):
            project_state.validate_project({"modules": [], "documents": bad})
    page = tmp_path / "page"
    project_state._save_project(page, ok)
    project_state._save_project(page, {"modules": [{"id": "m", "title": "T", "kind": "notes", "items": []}]})  # an agent's publish
    assert project_state.load_project(page)["documents"] == ok["documents"]  # keeps it, as board
    from agent_annotate.page_names import project_payload
    assert "documents" not in project_payload(page)


def test_the_macs_come_from_orcas_saved_runtimes(monkeypatch):
    monkeypatch.setattr(R, "_macs", [])
    monkeypatch.setattr(R.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="M1Max\n"))
    monkeypatch.setattr(R, "run_json", lambda argv, timeout=30: {"result": {"environments": [{"name": "M5Max"}, {"name": "M1Max16"}]}}
                        if argv[1:3] == ["environment", "list"] else {})
    assert R.macs() == [("M1 Max", None), ("M5 Max", "M5Max"), ("M1 Max 16", "M1Max16")]
    seen = []
    monkeypatch.setattr(R, "_remote_load", lambda env: seen.append(env) or {"recorded": False})
    monkeypatch.setattr(R, "load_entry", lambda sc, tsv: {"recorded": True})
    assert list(R.machine_load()) == ["M1 Max", "M5 Max", "M1 Max 16"] and seen == ["M5Max", "M1Max16"]
    monkeypatch.setattr(R, "_macs", [])
    monkeypatch.setattr(R, "run_json", lambda argv, timeout=30: (_ for _ in ()).throw(RuntimeError("no Orca")))
    assert R.macs() == [("M1 Max", None)]  # no Orca: this Mac alone, none named in code
