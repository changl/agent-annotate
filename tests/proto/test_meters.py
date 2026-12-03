"""Round 21 meters: per card, when it first came into view on his screen and when he answered it, and his clicks and keys in
between. The new view keeps them until Send, which carries them in the card's own decision write (decision.meter, no new
request); scripts/gate_overhead.py --pages reports them. An agent never reads them: round answers and bus events (what
`annotate inbox` prints) carry no meter. Also: an approve or restore refused with 409 at Send says what happened and what to do."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from test_decision_api import _call, _card, _events, _store
from test_decision_api import server as server  # noqa: F401
from test_p8b_gaps import WEB, _find, _node
from test_r18 import CHROME, _port

QJS = (WEB / "questions.js").read_text()
REF = (WEB / "reference.js").read_text()
ME = "reviewer@example.com"
_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("gate_overhead", _ROOT / "scripts" / "gate_overhead.py")
gate = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gate)


def test_the_page_meters_a_card_from_first_sight_to_answer():
    block = _find(r"  const MT = \{\};.*?addEventListener\('keydown', e => meterTick\(e, 'k'\), true\);", QJS)
    got = _node(f"""
let T = Date.parse('2026-12-03T10:00:00Z'), cb = null; Date.now = () => T;
class IntersectionObserver {{ constructor(f) {{ cb = f; }} observe() {{}} disconnect() {{}} }}
const prefs = new Map(), ctx = {{prefs: {{get: (k, d) => prefs.has(k) ? prefs.get(k) : d, set: (k, v) => prefs.set(k, v)}}}};
const S = {{hl: null}}, root = {{isConnected: true, querySelectorAll: () => []}}, on = {{}}, addEventListener = (t, f) => {{ on[t] = f; }};
const el = (q, input) => {{ const e = {{dataset: {{q}}, closest: s => s === CARD ? (q ? e : null) : s.startsWith('input') && input ? e : null}}; return e; }};
const c1 = el('c1'), c2 = el('c2'), body = el(null), box = el('c1', true);
const ev = (target, extra) => ({{target, isTrusted: true, ...extra}});
{block}
cb([{{isIntersecting: true, target: c1}}, {{isIntersecting: false, target: c2}}]);
T += 3000; cb([{{isIntersecting: true, target: c1}}]);  // seen again: the first sight stays
on.click(ev(c1)); on.click(ev(c1)); on.click(ev(c1, {{isTrusted: false}}));  // a script's click is not his
on.click(ev(c2)); on.click(ev(body));  // a card never in view, and the page around the cards
S.hl = 'c1'; on.keydown(ev(body, {{key: '1'}})); on.keydown(ev(body, {{key: 'Shift'}})); on.keydown(ev(box, {{key: 'o'}})); on.keydown(ev(box, {{key: 'k', repeat: true}}));
T += 9000; meterAt('c1', {{pick: 'a'}}); const first = prefs.get('q:meter').c1;
on.click(ev(c1)); T += 1000; meterAt('c1', {{pick: 'b'}}); const changed = prefs.get('q:meter').c1;
root.isConnected = false; on.click(ev(c1));  // another tab: not counted
meterAt('c1', {{pick: null, words: '  '}});  // the answer cleared (Send, Remove, Discard): its meter goes
meterAt('c2', {{pick: 'a'}});  // a card never seen here (an Undo from Send's sheet on another tab): no meter, not a 0 s one
console.log(JSON.stringify({{first, changed, gone: prefs.get('q:meter'), of: meterOf('c1') || null}}));
""")
    assert got["first"] == {"opened_at": "2026-12-03T10:00:00.000Z", "answered_at": "2026-12-03T10:00:12.000Z", "clicks": 2, "keys": 2}
    assert got["changed"] == {"opened_at": "2026-12-03T10:00:00.000Z", "answered_at": "2026-12-03T10:00:13.000Z", "clicks": 3, "keys": 2}
    assert got["gone"] == {} and got["of"] is None
    # setDraft marks every answer change; draw and an opened "Earlier updates" watch the cards; Send carries it in the decision body
    assert "if (typeof meterAt === \"function\" && ('pick' in patch || 'words' in patch)) meterAt(id, all[id]);" in QJS
    assert "zoomBars(root); meterWatch(true);" in QJS and "zoomBars(d); meterWatch(); }" in QJS
    assert QJS.count("defer_push: true, meter}") == 2


def _meter(opened="2026-12-03T10:00:00.000Z", answered="2026-12-03T10:00:12.500Z", clicks=2, keys=1):
    return {"opened_at": opened, "answered_at": answered, "clicks": clicks, "keys": keys}


def test_the_decision_keeps_the_meter_and_no_agent_reads_it(server):  # noqa: F811
    httpd, slug_dir, bus = server
    _, batch = _call(httpd, "POST", "/api/comments/batch", {"items": [_card("s:a"), _card("s:b"), _card("s:c")], "idempotency": "anchor"})
    a, b, c = batch["ids"]
    bad = [_meter(answered="2026-12-03T09:00:00.000Z"), {**_meter(), "extra": 1}, _meter(clicks=-1), _meter(keys=True), _meter(opened="yesterday")]
    status, resp = _call(httpd, "POST", f"/api/comments/{a}/decision", {"verdict": "select", "option_id": "accept", "text": "Yes",
                                                                        "defer_push": True, "meter": _meter()}, author=ME)
    assert status == 200 and resp["decision"]["meter"] == _meter()
    for m in bad:  # malformed: the answer still lands, without a meter
        status, resp = _call(httpd, "POST", f"/api/comments/{b}/decision", {"verdict": "comment", "text": "No", "defer_push": True, "meter": m}, author=ME)
        assert status == 200 and "meter" not in resp["decision"], m
    status, _ = _call(httpd, "POST", "/api/rounds/submit", {"note": "round"}, author=ME)
    assert status == 200
    stored = {x["id"]: x for x in _store(slug_dir)["anchors"]["s:a"] + _store(slug_dir)["anchors"]["s:b"]}
    assert stored[a]["decision"]["meter"] == _meter() and "meter" not in stored[b]["decision"]
    # what an agent reads: the bus (annotate inbox prints its events) and the round's answers say nothing of it
    assert "meter" not in (bus.read_text() + (slug_dir / "rounds.ndjson").read_text())
    assert [x["comment_id"] for x in _events(bus, "round_submitted")[0]["answers"]] == [a, b] and c


def test_the_gate_reports_the_meters_per_page_and_window(tmp_path, capsys):
    def page(name, meters):
        d = tmp_path / name
        d.mkdir()
        cards = [{"id": f"{name}{i}", "author": "agent:builder", "created_at": "2026-12-03T09:00:00Z", "text": "Rename?",
                  "decision_request": {"prompt": "Rename?", "options": [{"id": "a", "label": "Yes"}]},
                  "decision": {"verdict": "select", "option_id": "a", "text": "Yes", "by": ME, "ts": "2026-12-03T10:05:00Z",
                               **({"meter": m} if m else {})}} for i, m in enumerate(meters)]
        (d / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"s:a": cards}, "archived": {}}))
    page("fld", [_meter(answered="2026-12-03T10:00:10.000Z", clicks=1, keys=0), _meter(answered="2026-12-03T10:00:30.000Z", clicks=3, keys=4)])
    page("rebex", [_meter(answered="2026-12-03T10:00:20.000Z", clicks=2, keys=2), None])  # classic's answer: no meter
    assert gate.main(["--pages", str(tmp_path), "--since", "2026-12-01"]) in (0, 1)
    info = [x for x in capsys.readouterr().out.splitlines() if x.startswith("INFO")]
    assert info == [
        "INFO  window since 2026-12-01: 3 metered answers; median s open to answer, clicks and keys per decision: 20.0 s, 2.0 clicks, 2.0 keys",
        "INFO  fld: 2 metered answers; median s open to answer, clicks and keys per decision: 20.0 s, 2.0 clicks, 2.0 keys",
        "INFO  rebex: 1 metered answers; median s open to answer, clicks and keys per decision: 20.0 s, 2.0 clicks, 2.0 keys"]


def test_an_approve_refused_at_send_says_what_to_do():
    """classic's approve hint (library.js: "A newer version arrived. Read it, then approve."), at Send: the choice goes, the
    line reads the newer wording, and the toast says what happened and what to do, never "Send failed"."""
    top = _find(r"  const cpDraft = .*?\n  const cpPut = [^\n]*\n", REF)
    body = _find(r"  const cpChoice = .*?\n  function fromDelta", REF)[: -len("  function fromDelta")]
    got = _node(f"""
const S = {{cp: new Map(), cpEd: ''}}, prefs = new Map(), toasts = [];
let D = {{old: true}}, drawn = 0, reads = 0;
const draw = () => {{ drawn++; }}, keepDrafts = () => {{}}, here = () => true, rich = h => h, delta = h => ({{ops: [{{insert: h}}]}}), unsort = () => {{}};
const document = {{hidden: false, activeElement: null}}, el = {{querySelector: () => null}};
const X = {{copy: [['Foot', 'foot now', 'Needs you', 'foot before', [], 'foot', 'r2', 'r1', []]]}}, xOf = id => id === 'copy-library' ? X : null;
const ctx = {{prefs: {{get: (k, d) => prefs.has(k) ? prefs.get(k) : d, set: (k, v) => prefs.set(k, v)}}, toast: t => toasts.push(t),
  data: async (a, fresh) => {{ reads++; return {{area: a, fresh}}; }},
  api: async p => {{ throw new Error('copy has a newer revision; reload it before ' + (/approve/.test(p) ? 'approving' : 'saving')); }}}};
{top}{body}
(async () => {{
  const ck = 'ref:copy-library~c~0', out = {{}};
  for (const st of ['ok', 'old']) {{ const s = cpChoice(ck, st); S.cp.set(ck, s);
    const e = await cpSend(s, ck).then(() => null, e => e);
    out[st] = {{msg: e.message, notice: e.notice, kept: S.cp.has(ck), D, drawn}}; }}
  console.log(JSON.stringify(out));
}})();
""")
    for st, what in (("ok", "approval"), ("old", "choice of the earlier wording")):
        assert got[st]["msg"] == (f"A newer version of this text arrived, so your {what} was not sent. Read it in Reference, then "
                                  "choose again. Nothing was sent") and got[st]["notice"] is True
        assert got[st]["kept"] is False and got[st]["D"] == {"area": "reference", "fresh": True}
    assert "ctx.toast((e.notice ? e.message : 'Send failed: ' + e.message) + '. Your drafts are kept.');" in QJS
    assert re.search(r"A newer version arrived\. Read it, then approve\.", (WEB.parent / "library.js").read_text())


def test_in_chrome_a_card_opened_and_answered_stores_its_meter(tmp_path, monkeypatch):
    """M1 Max 16 and CI only (ANNOTATE_BROWSER_TESTS=1): the r16 fixture page, one card held in view 1.5 s, then answered by
    real clicks and keys (its option, its words box, two keys), then Send. The stored decision.meter matches what was done."""
    if not CHROME.exists() or not shutil.which("node"):
        pytest.skip("needs Google Chrome and node")
    from r16_fixture import make
    from r16_serve import start, still_running

    from agent_annotate.store import read_comments
    monkeypatch.setenv("ANNOTATE_PROTO_ROOT", str(tmp_path))
    page = make(tmp_path)
    still_running(monkeypatch.setattr)
    httpd = start(page, _port(), tmp_path)
    try:
        base = "http://127.0.0.1:%d/" % httpd.server_address[1]
        res = subprocess.run(["node", str(Path(__file__).parent / "meters_browser.mjs"), base], capture_output=True, text=True,
                             timeout=300, env={**os.environ, "CHROME": str(CHROME)})
    finally:
        httpd.shutdown()
        httpd.server_close()
    got = json.loads(res.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    assert got["receipt"].startswith("Sent") and got["left"] == {}  # sent, and the browser's copy is cleared
    card = next(c for items in read_comments(page)["anchors"].values() for c in items if c["id"] == "c39299")
    m = card["decision"]["meter"]
    assert (m["clicks"], m["keys"]) == (got["clicks"], got["keys"]) == (2, 2)
    at = lambda k: datetime.fromisoformat(m[k].replace("Z", "+00:00"))  # noqa: E731
    held = (at("answered_at") - at("opened_at")).total_seconds()
    assert 1.4 <= held <= got["held_ms"] / 1000 + 5, (held, got["held_ms"])
    # one of the writes the page already makes carried it; none is new, and nothing an agent reads has it
    posts = [p.split("?")[0] for p, b in got["sent"] if b and "meter" in b]
    assert posts == ["api/comments/c39299/decision"] and not any("meter" in p for p, _ in got["sent"])
    assert "meter" not in (page / "rounds.ndjson").read_text() + "".join(f.read_text() for f in (tmp_path / "bus").glob("*.ndjson"))
