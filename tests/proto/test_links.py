"""Pages & links data: this project's pages only, archived snapshots, folders, and People, named as the page names them (P2)."""

import json

from p3_fixture import name_pages

from agent_annotate.proto_data import links


def test_links(tmp_path, register):
    project, other = tmp_path / "proj", tmp_path / "other"
    for p in (project / "reviews" / "a", other / "b"):
        p.mkdir(parents=True)
    (project / "reviews" / "a" / "current.meta.json").write_text(json.dumps({"name": "Page A", "history": [{"version": "v1", "ts": "2026-11-01T00:00:00Z"}]}))
    register(project / "reviews" / "a", url="https://x/a/")
    register(other / "b", url="https://x/b/")

    page = project / "reviews" / "copy"
    (page / "plans" / "archive-2026-11-02" / "versions").mkdir(parents=True)
    (page / "plans" / "archive-2026-11-02" / "meta.json").write_text(json.dumps({"title": "Snap", "history": [{"version": "v1", "ts": "2026-11-02T00:00:00Z"}]}))
    (page / "plans" / "archive-2026-11-02" / "versions" / "v1.html").write_text("<p>snap</p>")
    (page / "current.meta.json").write_text(json.dumps({"name": "Copy", "current": "v9", "history": [{"version": "v9"}]}))
    (page / "project.json").write_text(json.dumps({"board": {"url": "https://board/p/x", "label": "Beads"}, "modules": [{"id": "resources", "kind": "links", "items": [
        {"label": "Linear: tasks", "url": "https://linear.app/t", "description": "Ask me@gmail.com"},
        {"label": "Admin (port 1): the shared server", "url": "https://host:1/admin", "description": "Tailnet only."},
        {"label": "The rest of the admin: review", "url": "https://host/r"}, {"label": "Batch review pull request 2", "url": "https://github.com/x/pull/2"}]}]}))
    (page / "comments.json").write_text(json.dumps({"schema_version": 2, "archived": {}, "anchors": {"x": [
        {"id": "1", "author": "me@gmail.com", "author_name": "Pat", "author_email": "me@gmail.com", "created_at": "2026-11-03T00:00:00Z"},
        {"id": "2", "author": "agent:claude", "author_name": "", "created_at": "2026-11-04T00:00:00Z"}],
        "doc:planning/04-delivery-scope.md~3": [{"id": "3", "author_name": "Pat", "text": "why", "created_at": "2026-11-02T00:00:00Z", "target": {"quote": "car"}}]}}))

    d = links.build(page)
    assert [p["name"] for p in d["pages"]] == ["Page A"]  # another project's page never shows
    # P3: every https link its project.json names comes along, with its description
    assert [(l["name"], l.get("ic")) for l in d["links"][1:3]] == [("Linear: tasks", "ext"), ("Admin (port 1): the shared server", "ext")]
    assert d["links"][2]["what"] == "Tailnet only." and len(d["links"]) == 5
    # a note on a Markdown file's line reloads with its selected words
    assert [(n["a"], n["target"]) for n in d["notes"]] == [("doc:planning/04-delivery-scope.md~3", {"quote": "car"})]
    assert d["archived"] == [{"id": "archive-2026-11-02", "v": "v1", "t": "Snap", "when": "2026-11-02", "size": ""}]
    assert d["people"] == [{"name": "Pat", "email": "me@gmail.com", "role": "owner", "seen": "2026-11-03"}]
    assert d["links"][0]["url"] == "https://board/p/x" and [f["name"] for f in d["folders"]] == ["reviews/copy"]
    assert all(l["url"] for l in d["links"])  # no address-less rows named for one project
    assert d["pages"][0]["why"] and d["kept"] == [] and d["docs"]["files"] == []
    assert "Ask me@gmail.com" in json.dumps(d)  # P2: the page's own words, unmasked


def test_long_page_archives_say_their_size_as_classic(tmp_path):
    """P8a: classic's Documents notice (shell.js archivePagesHtml): this page "Now · …", each archive page "Finished · …"."""
    page = tmp_path / "long"
    (page / "plans" / "archive-2026-10-20" / "versions").mkdir(parents=True)
    (page / "plans" / "archive-2026-10-20" / "meta.json").write_text(json.dumps({"title": "Archive Oct 2–20 · Gamma", "section": "archive",
        "history": [{"version": "v1", "ts": "2026-10-20T00:00:00Z"}], "archive": {"sections": 3, "screenshots": 4}}))
    (page / "plans" / "archive-2026-10-20" / "versions" / "v1.html").write_text("<p>old</p>")
    (page / "current.meta.json").write_text(json.dumps({"current": "v2", "history": [{"version": "v1", "sections": 9},
                                                                                      {"version": "v2", "sections": 1, "screenshots": 0}]}))
    d = links.build(page)
    assert d["size"] == "1 section" and d["archived"][0]["size"] == "3 sections · 4 screenshots"
    js = (links.Path(links.__file__).resolve().parents[1] / "web" / "proto" / "links.js").read_text()
    assert "` · Now · ${esc(D.size)}`" in js and "`Finished · ${esc(a.size)} · `" in js


def test_kept_documents_drop_scripts(tmp_path, register):
    ua = tmp_path / "usage-audit"
    (ua / "versions").mkdir(parents=True)
    (ua / "versions" / "v1.html").write_text("<h1>Usage audit</h1><script>x()</script><p>Ask pat@gmail.com about it</p><li>one</li>")
    (ua / "current.meta.json").write_text(json.dumps({"history": [{"version": "v1"}]}))
    register(ua, url="https://x/ua/")
    name_pages(tmp_path / "this", kept=[("Usage audit", "https://x/ua/"), ("Unregistered", "https://x/none/")])
    (doc,) = links.kept(tmp_path / "this")
    assert doc["id"] == "usage-audit" and doc["blocks"][0] == ["h", "Usage audit"] and ["li", "one"] in doc["blocks"]
    assert "Ask pat@gmail.com" in json.dumps(doc) and "x()" not in json.dumps(doc)  # P2: unmasked; scripts still dropped


def test_each_page_says_why_it_is_its_own():
    from pathlib import Path
    assert "meeting" in links._why("Admin team meeting, Nov 11", Path("/x/admin-meeting"), None)
    assert "taken from" in links._why("Rebex", Path("/x/rebex"), Path("/x/rebex"))
    assert "long" in links._why("Delivery roadmap", Path("/x/roadmap"), None)


def test_a_copy_shows_only_its_own_project(tmp_path, register):
    """Audit 3 finding 1: Rebex's and Agent Annotate's copies listed FastLane Drive's pages, folders and documents."""
    fld, rbx = tmp_path / "fld", tmp_path / "rebex"
    for p in (fld / "reviews" / "live", rbx / "reviews" / "rebex", rbx / "reviews" / "old", rbx / "repo" / ".git", rbx / "assets"):
        p.mkdir(parents=True)
    (rbx / "reviews" / "rebex" / "current.meta.json").write_text(json.dumps({"name": "Rebex decisions", "history": [{"version": "v1"}]}))
    register(fld / "reviews" / "live", url="https://x/live/")
    register(rbx / "reviews" / "rebex", url="https://x/rebex/")
    page = tmp_path / "proto-rebex"
    page.mkdir()
    (page / "current.meta.json").write_text(json.dumps({"name": "Rebex", "proto_copy_of": "rebex", "proto_source": str(rbx / "reviews" / "rebex")}))
    (page / "project.json").write_text(json.dumps({"modules": [
        {"kind": "links", "title": "Links", "items": [{"label": "Staging storefront", "url": "https://shop/"}, {"label": "Same shop", "url": "https://shop/"}]},
        {"kind": "links", "title": "Earlier pages (read-only)", "items": [{"label": "reviews/old → Library", "url": "https://x/reviews/old/?archived=1"}]}]}))

    d = links.build(page)
    assert [(p["name"], p["why"].split(";")[0]) for p in d["pages"]] == [("Rebex decisions", "the live review page this copy was taken from")]
    # the pages it replaced are archived links, read-only
    assert [(a["t"], a["url"], a["why"]) for a in d["archived"]] == [("Old", "https://x/reviews/old/?archived=1", "read-only: its work moved into this page's Library")]
    assert [f["name"] for f in d["folders"]] == ["rebex/repo", "reviews/rebex", "annotate-proto/reviews/proto-rebex"]
    assert [l["name"] for l in d["links"]] == ["Staging storefront"]  # its own links, once each; no Tester server
    assert d["kept"] == [] and d["docs"]["files"] == [] and "fld" not in json.dumps(d)

    # a copy whose source is unknown shows nothing rather than FastLane Drive's
    (page / "current.meta.json").write_text(json.dumps({"name": "Leadory", "proto_copy_of": "leadory"}))
    (page / "project.json").write_text("{}")
    d = links.build(page)
    assert d["pages"] == [] and d["folders"] == [] and d["links"] == []


def test_a_copy_lists_its_copy_library(tmp_path):
    """Audit4 finding 6: Rebex's Copy library is one of its pages, with a link; the row opens App text in Reference."""
    rbx, page = tmp_path / "rebex", tmp_path / "proto-rebex"
    for p in (rbx / "reviews" / "rebex", page):
        p.mkdir(parents=True)
    (page / "current.meta.json").write_text(json.dumps({"name": "Rebex", "proto_copy_of": "rebex", "proto_source": str(rbx / "reviews" / "rebex")}))
    (page / "copy.json").write_text(json.dumps({"blocks": [{"id": "a", "title": "Hero", "status": "needs_you", "current": "r1",
                                                            "revisions": [{"id": "r1", "delta": {"ops": [{"insert": "Hi"}]}}]}]}))
    [p] = links.build(page)["pages"]
    assert p["name"] == "Copy library" and p["ref"] == "copy-library" and p["why"] == "the app's text, in Reference · 1 pieces of text"
    assert "versions" not in p
    s = (links.Path(links.__file__).resolve().parents[1] / "web/proto/links.js").read_text()
    assert "p.versions != null ?" in s  # no "undefined versions" on the library row


def test_kept_document_lines_take_notes():
    """Audit 3 finding 4: a paragraph of a kept document (the Usage audit) opens the note composer, like a Markdown file's."""
    s = (links.Path(links.__file__).resolve().parents[1] / "web/proto/links.js").read_text()
    assert 'data-doc="doc:kept-${esc(d.id)}~p"' in s  # the click handler keys a line note as data-doc + '~' + line
    assert "const line = i => noteBox(ctx, D, `doc:kept-${d.id}~p~${i}`)" in s and "blocksHtml(d.blocks || [], ctx.esc, line, d.ids)" in s
    assert "/^\\d+$/.test(i || '')" in s  # only ~<n> names a chart bar; a line note never indexes the chart


def test_a_note_being_typed_is_a_draft_in_send():
    """Audit 8 running 1 and frame 3: the typed note is a draft (kept by "Unsent answers and notes"), listed in Send before
    Save, reopened after a reload; ⌘↵ in it saves and never reaches the frame's Send."""
    s = (links.Path(links.__file__).resolve().parents[1] / "web/proto/links.js").read_text()
    frame = (links.Path(links.__file__).resolve().parents[1] / "web/proto/frame.js").read_text()
    assert "draft:.*" in frame and "'draft:lnote'" in s  # the frame keeps or drops it with the other drafts
    assert "key: 'lnn:' + d.a, group: 'Notes'" in s and "(one(c, typed(c)))" in s
    assert "if (back) { openAt(D, dr.a); S.note = dr.a;" in s and "dr.a.startsWith(`doc:kept-${ka[1]}~`)" in s
    assert "(e.metaKey || e.ctrlKey) && e.key === 'Enter'" in s and "e.stopPropagation()" in s
    assert "if (!now || P.notes.same(now, k, target)) ctx.prefs.set('draft:lnote', null);" in s  # Save takes it out of the drafts
