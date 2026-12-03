"""P6: the new view's actions are real. Each request equals classic's for the same click (recorded from both views' own code,
then compared), the new view's requests reach the agent in the next Send on a flagged page, and no faked action is left."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_decision_api import _call, _card, _store  # noqa: E402
from test_decision_api import server as server  # noqa: E402,F401

from agent_annotate.categories import mark_finding_fixed, save_findings_sets  # noqa: E402
from agent_annotate.copy_state import load_copy, save_copy  # noqa: E402
from agent_annotate.proto_data import reference  # noqa: E402

SRC = Path(__file__).resolve().parents[2] / "src/agent_annotate"
WEB, DATA = SRC / "web/proto", SRC / "proto_data"
ME = "chang@example.com"
RQ = "0b0b0b0b-0000-4000-8000-000000000001"


def _seed(directory, httpd):
    """Three copy lines (each with an earlier and a current revision) and one fixed finding, on a page in the new view."""
    rev = lambda i, t: {"id": f"r{i}", "created_at": f"2026-10-0{i}T00:00:00+00:00", "author": {"id": "agent:builder"},  # noqa: E731
                        "status": "draft", "delta": {"ops": [{"insert": t + "\n"}]}}
    save_copy(directory, {"schema_version": 1, "blocks": [
        {"id": b, "title": b.capitalize(), "current": "r2", "status": "needs_you", "revisions": [rev(1, b + " before"), rev(2, b + " now")]}
        for b in ("hero", "tag", "foot")]})
    status, card = _call(httpd, "POST", "/api/comments", {**_card("d:gap"), "category": "findings", "finding": {"set": "design", "title": "Gap"}})
    assert status == 201
    save_findings_sets(directory, [{"id": "design", "label": "Design"}])
    mark_finding_fixed(directory, card["id"], by="agent:builder", note="Repaired", proof=[])
    meta = directory / "current.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "ui": "next"}))
    return card


def _record(lines, finding):
    """Run classic's request code (library.js, findings.js) and the new view's (reference.js) for the same clicks; return
    {click: {"classic": [path, body], "next": [path, body]}}."""
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node not installed")
    lib, fnd, ref = (SRC / "web/library.js").read_text(), (SRC / "web/findings.js").read_text(), (WEB / "reference.js").read_text()
    classic = {k: re.search(r"post\('\./api/copy/' \+ encodeURIComponent\(it\.id\) \+ '/%s', \{[^}]*\}\)" % k, lib)[0]
               for k in ("approve", "restore", "revisions")}
    classic["reopen"] = re.search(r"UI\.api\('\./api/comments/' \+ encodeURIComponent\(f\.id\) \+ '/reopen', \{ text \}\)", fnd)[0]
    cp_write = ref[ref.index("  const cpWrite = s =>"):ref.index("undefined, true);", ref.index("  const cpWrite = s =>")) + len("undefined, true);")]
    reopen = re.search(r"c\.api\(`api/comments/\$\{encodeURIComponent\(cid\)\}/reopen`, \{text: why\.trim\(\)\}, undefined, true\)", ref)[0]
    hero, tag, foot = (lines[k] for k in ("hero", "tag", "foot"))
    js = f"""
const RQ = {json.dumps(RQ)}, D = {{ops: [{{insert: 'Edited headline\\n', attributes: {{bold: true}}}}, {{insert: '\\n'}}]}};
const rec = (p, b) => [p.replace(/^\\.\\//, ''), b];
const run = (expr, env) => new Function('post', 'UI', 'crypto', ...Object.keys(env), 'return ' + expr)(rec, {{api: rec}}, {{randomUUID: () => RQ}}, ...Object.values(env));
const cpWrite = new Function('ctx', 'delta', {json.dumps(cp_write)} + '; return cpWrite;')({{api: rec}}, () => D);
const reopen = new Function('c', 'cid', 'why', 'return ' + {json.dumps(reopen)})({{api: rec}}, {json.dumps(finding)}, '  Still wrong  ');
const out = {{
  approve: {{classic: run({json.dumps(classic["approve"])}, {{it: {{id: {json.dumps(hero[5])}}}, last: {{id: {json.dumps(hero[6])}}}}}),
             next: cpWrite({{st: 'ok', b: {json.dumps(hero[5])}, r: {json.dumps(hero[6])}, e: {json.dumps(hero[7])}, rq: RQ}})}},
  restore: {{classic: run({json.dumps(classic["restore"])}, {{it: {{id: {json.dumps(tag[5])}}}, revisionId: {json.dumps(tag[7])}, latestOf: () => {json.dumps(tag[6])}, latestRev: () => null}}),
             next: cpWrite({{st: 'old', b: {json.dumps(tag[5])}, r: {json.dumps(tag[6])}, e: {json.dumps(tag[7])}, rq: RQ}})}},
  edit: {{classic: run({json.dumps(classic["revisions"])}, {{it: {{id: {json.dumps(foot[5])}}}, delta: D, intent: {{base: {json.dumps(foot[6])}, id: RQ}}}}),
          next: cpWrite({{st: 'edit', html: '<b>Edited headline</b>', b: {json.dumps(foot[5])}, r: {json.dumps(foot[6])}, e: {json.dumps(foot[7])}, rq: RQ}})}},
  reopen: {{classic: run({json.dumps(classic["reopen"])}, {{f: {{id: {json.dumps(finding)}}}, text: 'Still wrong'}}), next: reopen}},
}};
console.log(JSON.stringify(out));
"""
    r = subprocess.run([exe, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_each_action_sends_classics_request_and_reaches_the_agent_in_the_next_send(server):  # noqa: F811
    httpd, directory, _ = server
    card = _seed(directory, httpd)
    lines = {ln[5]: ln for ln in reference.copy_library(directory)["copy"]}
    fset = reference.finding_sets(directory)[0]["fset"]["items"][0]
    assert fset["id"] == card["id"] and fset["fix"] is True  # the new view offers Reopen on it
    assert [lines["hero"][6], lines["hero"][7]] == ["r2", "r1"]  # what api/copy needs: latest and earlier revision
    got = _record(lines, card["id"])
    for click, pair in got.items():
        assert pair["next"] == pair["classic"], (click, pair)  # same route, same body, same key order
        assert list(pair["next"][1]) == list(pair["classic"][1]), click
    assert got["approve"]["next"] == ["api/copy/hero/approve", {"revision_id": "r2", "request_id": RQ}]
    assert got["restore"]["next"] == ["api/copy/tag/restore", {"revision_id": "r1", "base_revision": "r2", "request_id": RQ}]
    assert got["edit"]["next"][0] == "api/copy/foot/revisions" and got["edit"]["next"][1]["base_revision"] == "r2"
    assert got["reopen"]["next"] == [f"api/comments/{card['id']}/reopen", {"text": "Still wrong"}]
    # the new view's recorded requests, replayed on the flagged page: each is stored for Send, and the next Send carries all four
    for click in ("approve", "restore", "edit", "reopen"):
        path, body = got[click]["next"]
        status, result = _call(httpd, "POST", "/" + path, body, author=ME)
        assert status == 200, (click, result)
    result = _call(httpd, "POST", "/api/rounds/submit", {}, author=ME)[1]
    assert result["edit_count"] == 3 and card["id"] in result["comment_ids"], result
    rnd = _call(httpd, "GET", "/api/history")[1]["rounds"][0]
    assert {(e["block_id"], e["status"]) for e in rnd["edits"]} == {("hero", "approved"), ("tag", "proposed"), ("foot", "proposed")}
    assert {a["category"] for a in rnd["answers"]} == {"findings"}
    assert not any(r.get("round_pending") for b in load_copy(directory)["blocks"] for r in b["revisions"])
    assert not _store(directory)["anchors"]["d:gap"][0].get("round_pending")
    # a Send that wrote a choice and then failed writes it again: the same request id is the same revision, never a second one
    status, again = _call(httpd, "POST", "/" + got["approve"]["next"][0], got["approve"]["next"][1], author=ME)
    assert status == 200 and len(again["blocks"][0]["revisions"]) == 3


def test_plan_topic_bodies_match_classics():
    """Plan filing is a topic (api/plan-topics): Move, Rename and Combine send classic's bodies (app.js)."""
    app, ref = (SRC / "web/app.js").read_text(), (WEB / "reference.js").read_text()
    assert "await UI.api('./api/plan-topics', change);" in app and "const topicApi = async b => topics(await ctx.api('api/plan-topics', b), b);" in ref
    for classic, new in (("post({ move: id, topic, ...(fresh ? { new: true } : {}) }", "topicChange({move: p.id, topic, ...(isNew ? {new: true} : {})}"),
                         ("post({ rename: from, to }", "topicChange({rename: old, to}"), ("post({ merge: from, into }", "topicChange({merge: from, into}")):
        assert classic in app and new in ref, (classic, new)


def test_no_faked_action_is_left():
    """No inert(...), no 'prototype: not sent' marker, no simulated Running action or plan filing, anywhere in the new view."""
    for f in [*WEB.glob("*.js"), *WEB.glob("*.css"), *WEB.glob("*.html"), *DATA.glob("*.py")]:
        s = f.read_text()
        for bad in ("inert(", "inertMark", "p-inert", "inert: true", "prototype: not sent", "data-rerun", "data-termmac", "data-plansec", "data-wmopen", "ref-file"):
            assert bad not in s, (f.name, bad)


def test_a_job_links_to_its_runs_in_windmill(tmp_path, monkeypatch):
    """Running links out: the address and workspace the wmill CLI is set to, never its token."""
    from agent_annotate.proto_data import running
    d = tmp_path / ".config/windmill"
    d.mkdir(parents=True)
    (d / "activeWorkspace").write_text("chang\n")
    (d / "remotes.ndjson").write_text(json.dumps({"name": "chang", "remote": "https://wm.example.test/", "workspaceId": "chang", "token": "SECRET"}) + "\n")
    monkeypatch.setattr(running, "HOME", tmp_path)
    link = running.wm_link()
    assert link == "https://wm.example.test/runs/{}?workspace=chang" and "SECRET" not in link
    monkeypatch.setattr(running, "HOME", tmp_path / "none")
    assert running.wm_link() == ""
