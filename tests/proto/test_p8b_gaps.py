"""P8b: the Library editor and Re-pin go through classic's routes with classic's bodies, and the last action with no route
(People) is gone. Each request is recorded from classic's code and the new view's for the same click, compared, then
replayed on a flagged page."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_decision_api import _call, _store  # noqa: E402
from test_decision_api import server as server  # noqa: E402,F401

from agent_annotate.copy_state import save_copy  # noqa: E402
from agent_annotate.proto_data import links, reference  # noqa: E402

SRC = Path(__file__).resolve().parents[2] / "src/agent_annotate"
WEB = SRC / "web/proto"
ME = "chang@example.com"


def _node(js):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node not installed")
    r = subprocess.run([exe, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _find(pattern, text):
    m = re.search(pattern, text, re.S)
    assert m, pattern
    return m[0]


def _record():
    """Classic's Library comment (library.js saveComment), re-pin (shell.js completeRepin) and author (authorValue), and the
    new view's for the same clicks (reference.js Save on a copy line, questions.js Move)."""
    lib, shell = (SRC / "web/library.js").read_text(), (SRC / "web/shell.js").read_text()
    ref, q = (WEB / "reference.js").read_text(), (WEB / "questions.js").read_text()
    c_target = _find(r"const target = Object\.assign\(\{ copy_block: it\.id \}[^;]*;", lib)
    c_create = _find(r"D\(\)\.createComment\('copy:' \+ it\.id, labelOf\(it\), text, undefined, target, \{ category: 'library' \}\)", lib)
    c_repin = _find(r"apiPutComment\(id, \{\s*anchor_id: anchorId,.*?\n  \}\)", shell)
    c_author = _find(r"function authorValue\(identity\) \{.*?\n\}", shell)
    n_tg = _find(r"const tg = \(a, t\) =>[^\n]*;", ref)
    n_meta = _find(r"if \(k\.startsWith\('copy:'\)\) return \{category: 'library'\};", ref)
    n_save = _find(r"ctx\.api\('api/comments', \{anchor_id: k, anchor_label: src \? src\.dataset\.label : 'Reference', text, target: tg\(k, target\), \.\.\.noteMeta\(k\)\}\)", ref)
    n_author = _find(r"const authorOf = i =>[^\n]*;", q)
    n_move = _find(r"api\(`api/comments/\$\{encodeURIComponent\(id\)\}`, \{\.\.\.p, reanchor: \{strategy: 'manual-repin'[^\n]*'PUT'\)", q)
    js = f"""
const ID = [{{name: 'Chang', email: {json.dumps(ME)}}}, {{name: {json.dumps(ME)}, email: {json.dumps(ME)}}}, {{name: 'Pat', email: 'reviewer:abc'}}, {{email: 'reviewer:abc'}}, null];
{c_author}
{n_author}
const authors = ID.map(i => [authorValue(i), authorOf(i)]);
const rec = (p, b) => [p.replace(/^\\.\\//, ''), b];
const out = {{authors, comment: {{}}, repin: {{}}}};
for (const [quote, sel] of [['now', {{schema: 1, tag: 'td', quote: 'now', at: 0}}], [null, undefined]]) {{
  const text = 'Say it plainer';
  const classic = (() => {{
    const pendingQuote = quote, it = {{id: 'hero'}}, labelOf = () => 'Hero';
    const D = () => ({{createComment: (a, l, t, v, target, extra) => ({{anchor_id: a, text: t, target, ...extra}})}});
    {c_target}
    return {c_create};
  }})();
  const next = (() => {{
    {n_tg}
    function noteMeta(k) {{ {n_meta} return {{}}; }}
    const ctx = {{api: rec}}, k = 'copy:hero', src = {{dataset: {{label: 'Hero'}}}}, target = sel;
    return {n_save};
  }})();
  out.comment[String(quote)] = {{classic, next}};
}}
const anchorId = 'copy:tag', anchorLabel = 'Tag', AUTHOR = authorValue(ID[0]), id = 'n1', target = null;
const apiPutComment = (i, b) => b;
const classic = {c_repin};
const p = {{anchor_id: anchorId, anchor_label: anchorLabel, target: null}}, by = authorOf(ID[0]);
const api = (path, b, m) => [path, b, m];
out.repin = {{classic, next: {n_move}}};
console.log(JSON.stringify(out));
"""
    return _node(js)


def test_library_comment_and_repin_send_classics_request_and_land(server):  # noqa: F811
    httpd, directory, _ = server
    got = _record()
    # the author a re-pin names: classic's AUTHOR for a signed-in name, a bare email, a review link's reader, and nobody
    assert all(a == b for a, b in got["authors"]), got["authors"]
    # a note on a Copy library line is classic's Library comment: anchor, category and target (block and selected words)
    for quote, pair in got["comment"].items():
        path, body = pair["next"]
        assert path == "api/comments"
        classic = pair["classic"]
        assert {k: body[k] for k in ("anchor_id", "text", "category")} == {k: classic[k] for k in ("anchor_id", "text", "category")}, quote
        assert {k: body["target"][k] for k in classic["target"]} == classic["target"], quote  # copy_block (+ selected_quote)
    assert got["comment"]["now"]["next"][1]["target"]["selected_quote"] == "now"
    assert got["comment"]["null"]["next"][1]["target"] == {"copy_block": "hero"}
    # a re-pin: the same patch, its reanchor named as classic names it; only its time differs
    classic, (path, body, method) = got["repin"]["classic"], got["repin"]["next"]
    assert path == "api/comments/n1" and method == "PUT"
    for b in (classic, body):
        b["reanchor"].pop("ts")
    assert {k: classic[k] for k in ("anchor_id", "anchor_label", "target", "reanchor")} == body, (classic, body)
    assert body["reanchor"] == {"strategy": "manual-repin", "confidence": 1.0, "by": f"Chang <{ME}>"}

    # replayed on a flagged page: the note lists at its line in Reference, a re-pin moves it, and Send carries it
    save_copy(directory, {"schema_version": 1, "blocks": [
        {"id": b, "title": b.capitalize(), "current": "r1", "status": "needs_you",
         "revisions": [{"id": "r1", "created_at": "2026-10-01T00:00:00+00:00", "author": {"id": "agent:builder"}, "status": "draft",
                        "delta": {"ops": [{"insert": f"{b} now\n"}]}}]} for b in ("hero", "tag")]})
    meta = directory / "current.meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "ui": "next"}))
    status, note = _call(httpd, "POST", "/api/comments", got["comment"]["now"]["next"][1], author=ME)
    assert status == 201, note
    assert [(n["a"], n["target"]["selected_quote"]) for n in reference.notes(directory)] == [("copy:hero", "now")]
    status, moved = _call(httpd, "PUT", f"/api/comments/{note['id']}", {**body, "reanchor": {**body["reanchor"], "ts": "2026-12-03T00:00:00Z"}}, author=ME)
    assert status == 200, moved
    stored = _store(directory)["anchors"]["copy:tag"][0]
    assert stored["id"] == note["id"] and stored["reanchor"]["strategy"] == "manual-repin" and stored["reanchor"]["by"] == f"Chang <{ME}>"
    assert "copy:hero" not in _store(directory)["anchors"]
    assert [n["a"] for n in reference.notes(directory)] == ["copy:tag"]
    result = _call(httpd, "POST", "/api/rounds/submit", {}, author=ME)[1]
    assert note["id"] in result["comment_ids"], result


def test_copy_links_follow_classics_rule():
    """The editor keeps a link only where classic's Library would (library.js safeLink); else its words stay, unlinked."""
    lib, ref = (SRC / "web/library.js").read_text(), (WEB / "reference.js").read_text()
    classic = _find(r"function safeLink\(v\) \{.*?\n  \}", lib)
    new = _find(r"function safeLink\(v\) \{.*?\n  \}", ref)
    cases = ["https://example.com/shop", "http://example.com", "mailto:a@example.com", "mailto:", "javascript:alert(1)", "https://user:pw@example.com",
             "https://exa mple.com", "https://example.com\\x", "ftp://example.com", "/relative", "", "HTTPS://EXAMPLE.COM", "https://"]
    got = _node(f"const C = (() => {{ {classic}; return safeLink; }})(), N = (() => {{ {new}; return safeLink; }})();"
                f"console.log(JSON.stringify({json.dumps(cases)}.map(v => [v, C(v), N(v)])));")
    assert all(c == n for _, c, n in got), [g for g in got if g[1] != g[2]]
    assert [v for v, c, _ in got if c] == ["https://example.com/shop", "http://example.com", "mailto:a@example.com", "HTTPS://EXAMPLE.COM"]


def test_the_editor_has_classics_formats():
    """Classic's toolbar formats, each in the editor's buttons and in the delta it sends (headings: P8c's three levels)."""
    ref = (WEB / "reference.js").read_text()
    rte = _find(r"const RTE = \[.*?\];", ref)
    for cmd in ("'bold'", "'italic'", "'underline'", "'strikeThrough'", "'formatBlock:p'", "'formatBlock:h1'", "'formatBlock:h2'", "'formatBlock:h3'", "'formatBlock:blockquote'", "'insertUnorderedList'",
                "'insertOrderedList'", "'createLink'", "'undo'", "'redo'"):
        assert cmd in rte, cmd
    assert "U: 'underline'" in ref and "e.parentNode.nodeName === 'OL' ? 'ordered' : 'bullet'" in ref


def test_people_is_gone(tmp_path):
    """No People page: classic has no route that changes who can open a page (only the signin CLI), so nothing to wire."""
    for f in (WEB / "links.js", WEB / "links.css", WEB / "frame.js", WEB / "icons.js"):
        s = f.read_text()
        for bad in ("data-people", "function people(", "l-prow", "ROLEHINT", "member@example.com", "people:"):
            assert bad not in s, (f.name, bad)
    page = tmp_path / "p"
    page.mkdir()
    (page / "current.meta.json").write_text(json.dumps({"name": "P", "current": "v1", "history": [{"version": "v1"}]}))
    (page / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {}, "archived": {}}))
    assert "people" not in links.build(page)


# each note composer in the new view: (file, the wrapper the archived rule hides, the textarea inside it)
COMPOSERS = [("reference.js", 'class="rf-box"', 'id="rf-nt"'), ("links.js", 'class="l-nbox"', 'id="l-nt"'), ("history.js", 'class="h-nbox"', 'id="h-nt"'),
             ("history.js", 'class="qnote h-cnote"', 'id="h-et"'), ("questions.js", 'class="qnote"', "data-notetext"),
             ("questions.js", 'class="qnote new"', "data-notetext"), ("questions.js", 'class="nkedit"', "data-nedtext"),
             ("questions.js", 'class="nkreply"', "data-nreplytext"), ("reference.js", "", "data-reopen=")]
# textareas that are not a note on this page: answers and replies (P8a hides them on an archived page), General feedback (Send's,
# which an archived page has none of), a task's comment (the board's, not this page's)
NOT_NOTES = ("data-words", "data-replytext", "data-general", "data-tcm")


def test_an_archived_page_shows_no_note_composer():
    """P8a's 410: an archived page refuses a note write. One check (body.p-ro, set once by the frame from head.json read_only)
    hides every tab's composer, so no words are typed into a box whose Save can only fail."""
    css, frame = (WEB / "frame.css").read_text(), (WEB / "frame.js").read_text()
    assert "document.body.classList.toggle('p-ro', P.readOnly)" in frame
    rule = _find(r"body\.p-ro :is\([^)]*\)[^{]*\)\{display:none\}", css)
    for f, box, area in COMPOSERS:
        s = (WEB / f).read_text()
        if box:
            assert re.search(re.escape(box) + r".{0,300}?<textarea " + re.escape(area), s, re.S), (f, box, area)
            cls = box[len('class="'):-1]
            assert ("." + cls.split()[0] in rule and cls.split()[0] != "qnote") or ".qnote:has(> textarea)" in rule, (f, cls)
        else:
            assert "textarea[data-reopen]" in rule and "[data-freopen]" in rule
    # every textarea in the new view is a composer above or one that is not a note: a new composer must join the rule
    for f in WEB.glob("*.js"):
        for m in re.finditer(r"<textarea ([^>]{0,80})", f.read_text()):
            attrs = m[1]
            assert any(a in attrs for cf, _, a in COMPOSERS if cf == f.name) or any(a in attrs for a in NOT_NOTES), (f.name, attrs)
