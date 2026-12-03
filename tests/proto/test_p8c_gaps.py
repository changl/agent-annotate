"""P8c: the Library editor's last two gaps with classic. Its heading levels are classic's (Text, Heading 1-3, saved as Quill
header 1-3, and a classic edit opens with them), and classic's newer-revision notice blocks a save over a newer copy the same
way: Save first reads api/copy, a newer revision he has not been told of shows the notice and saves nothing, the next Save
replaces it; the editor polls every 8 s as classic's; a 409 at Send opens the editor again with his words and the notice."""

import json
import re
import uuid

from test_p8b_gaps import SRC, WEB, _find, _node  # first: it puts tests/ on the path, for test_decision_api

from test_decision_api import _call  # noqa: E402
from test_decision_api import server as server  # noqa: E402,F401

from agent_annotate.copy_state import save_copy
from agent_annotate.proto_data import reference

ME = "chang@example.com"
REF = (WEB / "reference.js").read_text()
LIB = (SRC / "web/library.js").read_text()
CLASSIC_DELTA = [{"insert": "Title"}, {"insert": "\n", "attributes": {"header": 1}}, {"insert": "Sub"}, {"insert": "\n", "attributes": {"header": 2}},
                 {"insert": "Small"}, {"insert": "\n", "attributes": {"header": 3}},
                 {"insert": "Buy", "attributes": {"bold": True, "link": "https://example.com/shop"}}, {"insert": " now\n"},
                 {"insert": "One"}, {"insert": "\n", "attributes": {"list": "ordered"}}, {"insert": "Two"}, {"insert": "\n", "attributes": {"list": "ordered"}}]


def test_heading_levels_are_classics():
    classic = [int(v) for v in re.findall(r'<option value="(\d)">Heading \1</option>', _find(r"function toolbarHtml\(\) \{.*?\n  \}", LIB))]
    rte = _find(r"const RTE = \[.*?\];", REF)
    assert classic == [1, 2, 3] and [int(v) for v in re.findall(r"'formatBlock:h(\d)'", rte)] == classic
    assert "'formatBlock:p', 'Text'" in rte and '<option value="">Text</option>' in LIB  # classic's Text: a heading back to a line
    assert "H1: {header: 1}, H2: {header: 2}, H3: {header: 3}" in REF and "H[1-3]|BLOCKQUOTE|UL" in REF


def test_a_classic_edit_opens_with_its_formats():
    """fromDelta: classic's Quill document as the editor's tags, so an edit made in classic reads the same here."""
    fn = _find(r"function fromDelta\(ops\) \{.*?\n  \}", REF)
    got = _node("const esc = s => String(s).replace(/[&<>\"']/g, c => `&#${c.charCodeAt(0)};`);" + fn + f"console.log(JSON.stringify(fromDelta({json.dumps(CLASSIC_DELTA)})));")
    assert got == ('<h1>Title</h1><h2>Sub</h2><h3>Small</h3><p><a href="https://example.com/shop"><b>Buy</b></a> now</p>'
                   "<ol><li>One</li><li>Two</li></ol>")


def test_a_copy_line_carries_its_latest_revision_whole(tmp_path):
    long = "word " * 200
    save_copy(tmp_path, {"schema_version": 1, "blocks": [{"id": "hero", "title": "Hero", "current": "r1", "status": "needs_you", "revisions": [
        {"id": "r1", "created_at": "2026-10-01T00:00:00+00:00", "author": {"id": "agent:builder"}, "status": "draft", "delta": {"ops": [{"insert": "Old\n"}]}},
        {"id": "r2", "created_at": "2026-10-02T00:00:00+00:00", "author": {"id": "agent:builder"}, "status": "draft",
         "delta": {"ops": CLASSIC_DELTA + [{"insert": long + "\n"}]}}]}]})
    line = reference.copy_library(tmp_path)["copy"][0]
    assert line[6] == "r2" and line[8] == CLASSIC_DELTA + [{"insert": long + "\n"}]  # not the 600-character cut of line[1]


def _flow():
    """cpSave, cpCheck and cpSend run with a stub page: the server's latest revision is `latest`, refuse makes the write a 409."""
    top = _find(r"  const cpDraft = .*?\n  const cpPut = [^\n]*\n", REF)
    body = _find(r"  const cpChoice = .*?\n  function fromDelta", REF)[: -len("  function fromDelta")]
    return f"""
const S = {{cp: new Map(), cpEd: ''}}, prefs = new Map(), toasts = [], posts = [];
let latest = 'r2', refuse = false, drawn = 0;
const draw = () => {{ drawn++; }}, keepDrafts = () => {{}}, here = () => true, rich = h => h, delta = h => ({{ops: [{{insert: h + '\\n'}}]}});
const document = {{hidden: false, activeElement: null}}, st = {{textContent: ''}}, rte = {{innerHTML: 'My text.', focus() {{}}}};
const el = {{querySelector: s => s === '.rf-rte' ? rte : s === '.rf-cpst' ? st : null}};
const X = {{copy: [['Foot', 'foot now', 'Needs you', 'foot before', [], 'foot', 'r2', 'r1', []]]}}, xOf = id => id === 'copy-library' ? X : null;
const ctx = {{prefs: {{get: (k, d) => prefs.has(k) ? prefs.get(k) : d, set: (k, v) => prefs.set(k, v)}}, toast: t => toasts.push(t),
  api: async (p, b) => {{ if (p === 'api/copy') return {{blocks: [{{id: 'foot', revisions: [{{id: 'r1'}}, {{id: latest, delta: {{ops: [{{insert: latest + '\\n'}}]}}}}]}}]}};
    posts.push([p, b]); if (refuse) throw new Error('copy has a newer revision; reload it before saving'); return {{}}; }}}};
{top}{body}
(async () => {{
  const ck = 'ref:copy-library~c~0', out = {{}}, open = () => {{ S.cpEd = ck; prefs.set('draft:rcped', {{ck, r: cpNewest(ck)}}); }};
  // classic's "notice before any save": opened on r2, r3 saved elsewhere; Save shows the notice, keeps his words, saves nothing
  open(); latest = 'r3';
  await cpSave(ck); out.first = {{saved: S.cp.has(ck), stale: cpStale(ck), html: cpDraft().html, open: S.cpEd}};
  await cpSave(ck); out.again = {{r: S.cp.get(ck).r, html: S.cp.get(ck).html, open: S.cpEd}};
  // nothing newer: Save keeps it at once
  open(); await cpSave(ck); out.plain = S.cp.get(ck).r;
  // classic's "save refused with 409": r4 lands before Send; the write fails, the editor opens with his words and the notice
  latest = 'r4'; refuse = true;
  out.err = await cpSend(S.cp.get(ck), ck).then(() => '', e => e.message);
  out.refused = {{saved: S.cp.has(ck), open: S.cpEd, html: cpDraft().html, stale: cpStale(ck), notice: STALE}};
  refuse = false; await cpSave(ck); await cpSend(S.cp.get(ck), ck); out.replaced = posts[posts.length - 1];
  // classic's poll: nothing typed, the editor moves to the newer revision; words typed stay and the notice shows
  open(); latest = 'r5'; await cpCheck(); out.untyped = {{r: cpDraft().r, stale: cpStale(ck), notice: st.textContent}};
  cpPut('Mine'); latest = 'r6'; await cpCheck(); out.typed = {{r: cpDraft().r, html: cpDraft().html, notice: st.textContent}};
  // Cancel with the notice showing loads the newer version (the click handler's own branch, run here)
  out.toasts = toasts;
  console.log(JSON.stringify(out));
}})();
"""


def test_a_newer_revision_blocks_the_save_as_classics():
    stale = _find(r"const STALE_NOTE = '[^']*';", LIB).split("'")[1]
    assert f"const STALE = '{stale}';" in REF
    got = _node(_flow())
    assert got["first"] == {"saved": False, "stale": True, "html": "My text.", "open": "ref:copy-library~c~0"}
    assert got["again"] == {"r": "r3", "html": "My text.", "open": ""}  # the second Save replaces the newer revision, as classic's
    assert got["plain"] == "r3"
    assert got["err"] == "copy has a newer revision; reload it before saving"
    assert got["refused"] == {"saved": False, "open": "ref:copy-library~c~0", "html": "My text.", "stale": True, "notice": stale}
    path, body = got["replaced"]
    assert path == "api/copy/foot/revisions" and body["base_revision"] == "r4" and body["delta"] == {"ops": [{"insert": "My text.\n"}]}
    assert got["untyped"] == {"r": "r5", "stale": False, "notice": ""}
    assert got["typed"] == {"r": "r5", "html": "Mine", "notice": stale}
    assert got["toasts"] == ["Edit saved"] * 3
    # Cancel with the notice showing loads the newer revision; without it, it closes the editor
    cancel = _find(r"if \(d\.cpcancel !== undefined\) \{.*?return draw\(\); \}", REF)
    assert "if (cpStale(S.cpEd)) { ctx.prefs.set('draft:rcped', {ck: S.cpEd, r: cpNewest(S.cpEd)}); return draw(); }" in cancel
    assert "setInterval(cpCheck, 8000)" in REF and "setInterval(checkCopy, 8000)" in LIB


def test_replayed_on_a_flagged_page(server):  # noqa: F811
    """The server's 409 says what cpWrite looks for, and a heading edit lands as classic's delta and comes back on the line."""
    httpd, directory, _ = server
    meta = directory / "current.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "ui": "next"}))
    save_copy(directory, {"schema_version": 1, "blocks": [{"id": "foot", "title": "Foot", "current": "r1", "status": "needs_you", "revisions": [
        {"id": "r1", "created_at": "2026-10-01T00:00:00+00:00", "author": {"id": "agent:builder"}, "status": "draft", "delta": {"ops": [{"insert": "Foot\n"}]}}]}]})
    status, doc = _call(httpd, "POST", "/api/copy/foot/revisions", {"delta": {"ops": CLASSIC_DELTA}, "base_revision": "r1", "request_id": str(uuid.uuid4())}, author=ME)
    assert status == 200, doc
    assert reference.copy_library(directory)["copy"][0][8] == CLASSIC_DELTA
    status, err = _call(httpd, "POST", "/api/copy/foot/revisions", {"delta": {"ops": [{"insert": "Mine\n"}]}, "base_revision": "r1", "request_id": str(uuid.uuid4())}, author=ME)
    assert status == 409 and re.search("newer revision", err["error"]), err
