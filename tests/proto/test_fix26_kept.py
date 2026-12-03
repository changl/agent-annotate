"""r12 audit22 reference 1-2: a published page's notes live in its own store, in 2.32.8's shape, whichever saved them;
Go to it on an earlier plan revision keeps that revision for a row or a cell picture's point."""
import json
import re
from pathlib import Path

from p3_fixture import name_pages
from test_fix24_kept import published

from agent_annotate.proto_data import links, reference
from agent_annotate.proto_data import published as pub

REF = (Path(__file__).resolve().parents[2] / "src" / "agent_annotate" / "web" / "proto" / "reference.js").read_text()
P = "doc:kept-admin-meeting~p"


def note(i, a, text, target=None):  # as 2.32.8 saves one (release-carry-points.ndjson)
    return {"id": i, "anchor_id": a, "text": text, "status": "open", "author": "reviewer@example.invalid", "author_name": "Reviewer",
            "created_at": "2026-11-21T10:00:00Z", **({"target": target} if target else {})}


RELEASED = [note("w", "s:kept:p2", "words", {"schema": 1, "tag": "p", "selected_quote": "the picture"}),
            note("r", "tbl:kept:row:first", "row", {"tag": "td", "offset": {"dx": .3, "dy": .4}, "css": "td:nth-of-type(2)"}),
            note("c", "tbl:kept:row:first", "cell", {"tag": "img", "offset": {"dx": .3, "dy": .4}, "css": "td:nth-of-type(2) > figure:nth-of-type(2) > img:nth-of-type(1)"}),
            note("p", "fig:wide", "point", {"tag": "img", "offset": {"dx": .3, "dy": .4}, "css": "img:nth-of-type(1)"})]


URL = "https://h.test/annotate/reviews/admin-meeting/"


def meeting(tmp_path, monkeypatch, tabs=()):
    """P3: the meeting is a registered page the prototype page's project.json links to."""
    from agent_annotate import cli
    from agent_annotate.proto_data import project
    html, page = published(tmp_path)
    page = page.rename(tmp_path / "admin-meeting")
    monkeypatch.setattr(cli, "_registry_entries", lambda: [("proj", "admin-meeting", {"slug_dir": str(page), "public_url": URL})])
    project._reg.clear()
    (page / "versions").mkdir()
    (page / "versions" / "v1.html").write_text(html)
    (page / "current.meta.json").write_text(json.dumps({"history": [{"version": "v1", "ts": "2026-11-20T00:00:00Z"}]}))
    store = {"schema_version": 2, "anchors": {}, "archived": {}}
    for n in RELEASED:
        store["anchors"].setdefault(n["anchor_id"], []).append(n)
    (page / "comments.json").write_text(json.dumps(store))
    proto = tmp_path / "proto"
    name_pages(proto, tabs=tabs, kept=[("Admin team meeting", URL)])
    (proto / "current.meta.json").write_text(json.dumps({"ui": "proto"}))
    (proto / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {}, "archived": {}}))
    return page, proto


def test_released_notes_show_on_their_places_in_the_kept_reader(tmp_path, monkeypatch):
    page, proto = meeting(tmp_path, monkeypatch)
    got = {n["id"]: n for n in links._build(proto)["notes"]}
    assert got["w"]["a"] == f"{P}~s:kept:p2" and got["w"]["target"]["quote"] == "the picture"
    assert got["r"]["a"] == f"{P}~tbl:kept:row:first"
    assert got["c"]["a"] == f"{P}~tbl:kept:row:first~p2"  # the second picture in the row: Proto.media.pk
    assert got["p"]["a"] == f"{P}~fig:wide"
    assert not any(n["sent"] for n in got.values())  # unsent there, so listed in Send


def handler(proto):
    from agent_annotate.sync_server import make_handler
    H = make_handler(proto, slug="proto")
    return H.__new__(H)


def by_id(store):
    return {c["id"]: (part, a, c) for part in ("anchors", "archived") for a, v in store[part].items() for c in v}


def server(proto):
    import threading

    from agent_annotate.sync_server import ReviewHTTPServer, make_handler
    httpd = ReviewHTTPServer(("127.0.0.1", 0), make_handler(proto, slug="proto", local_author="reviewer@example.invalid"))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    origin = "http://%s:%d" % httpd.server_address

    def call(method, path, body=None):
        import http.client
        conn = http.client.HTTPConnection(*httpd.server_address, timeout=5)
        conn.request(method, path, body=json.dumps(body) if body is not None else None,
                     headers={"Content-Type": "application/json", "Origin": origin, "Sec-Fetch-Site": "same-origin"})
        r = conn.getresponse()
        out = r.status, r.read()
        conn.close()
        return out
    return httpd, call


def test_a_save_never_writes_the_publications_store(tmp_path, monkeypatch):
    """P1: published left the store layer. The page's own store holds only its own notes; a release note is read
    through the overlay (reference.notes) and never enters this page's comments.json."""
    page, proto = meeting(tmp_path, monkeypatch)
    live = page / "comments.json"
    before, stamp = live.read_bytes(), live.stat().st_mtime_ns
    h = handler(proto)
    store = h._v2_load()
    assert not by_id(store)  # no release note in the page's own store
    store["anchors"].setdefault(f"{P}~s:kept:p1", []).append({"id": "new", "anchor_id": f"{P}~s:kept:p1", "text": "own"})
    h._v2_save(store)
    assert live.read_bytes() == before and live.stat().st_mtime_ns == stamp
    assert set(by_id(json.loads((proto / "comments.json").read_text()))) == {"new"}
    got = {n["id"] for n in links._build(proto)["notes"]}
    assert got == {"w", "r", "c", "p", "new"}  # the overlay still shows the release notes beside the page's own


def test_release_notes_are_read_only_in_the_new_view(tmp_path, monkeypatch):
    """Lead's decision 2: a kept document's notes are read-only here; writes to them reach neither store."""
    page, proto = meeting(tmp_path, monkeypatch)
    live = page / "comments.json"
    before, stamp = live.read_bytes(), live.stat().st_mtime_ns
    own = (proto / "comments.json").read_bytes()
    httpd, call = server(proto)
    try:
        assert call("PUT", "/api/comments/w", {"text": "edited in the new view"})[0] == 404
        assert call("DELETE", "/api/comments/p")[0] == 404
        assert call("POST", "/api/comments/r/archive", {})[0] == 404
        served = {c["id"] for _, _, c in pub._items(json.loads(call("GET", "/comments.json")[1]))}
        assert served == set()  # main's api serves this page's own store only
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert live.read_bytes() == before and live.stat().st_mtime_ns == stamp
    assert (proto / "comments.json").read_bytes() == own
    got = {n["id"]: n for n in reference.notes(proto)}
    assert got["w"]["text"] == "words" and all(got[i]["ro"] for i in "wrcp")


def test_remove_holds_when_two_readers_share_one_publications_folder(tmp_path, monkeypatch):
    """One folder is both a kept document and a Reference tab, so each release note is read twice;
    the overlay's merge and split still agree (export() and the sandbox shape check use them)."""
    page, proto = meeting(tmp_path, monkeypatch, tabs=[("audit", "Usage audit", URL)])
    (page / "current.html").write_text((page / "versions" / "v1.html").read_text())
    store = pub.merge(proto, json.loads((proto / "comments.json").read_text()))
    assert len(store["_published"]["pub"]["p"]) == 2
    first = next(v for v in store["anchors"].values() if any(c["id"] == "p" for c in v))
    first[:] = [c for c in first if c["id"] != "p"]
    own = pub.split(proto, store)
    assert [c["status"] for v in own["archived"].values() for c in v if c["id"] == "p"] == ["deleted"]
    assert "p" not in {c["id"] for _, _, c in pub._items(pub.merge(proto, own)) if c.get("status") != "deleted"}


def test_the_shape_check_export_puts_a_prototype_note_in_2_32_8s_shape(tmp_path, monkeypatch):
    page, proto = meeting(tmp_path, monkeypatch)
    store = pub.merge(proto, {"schema_version": 2, "anchors": {}, "archived": {}})
    store["anchors"][f"{P}~tbl:kept:row:first~p1"] = [
        {"id": "new", "anchor_id": f"{P}~tbl:kept:row:first~p1", "text": "proto point", "target": {"schema": 1, "tag": "img", "offset": {"dx": .5, "dy": .5}}}]
    store["anchors"][f"{P}~s:kept:p1"] = [{"id": "q", "anchor_id": f"{P}~s:kept:p1", "text": "words", "target": {"schema": 1, "tag": "p", "quote": "Intro"}}]
    before = (page / "comments.json").read_bytes()
    out = by_id(pub.export(proto, page, store))
    assert (page / "comments.json").read_bytes() == before
    assert set(out) == {"w", "r", "c", "p", "new", "q"} and out["c"][2] == RELEASED[2]
    assert out["new"][1] == "tbl:kept:row:first" and out["new"][2]["target"]["css"] == "td:nth-of-type(2) > figure:nth-of-type(1) > img:nth-of-type(1)"
    assert out["q"][1] == "s:kept:p1" and out["q"][2]["target"]["selected_quote"] == "Intro"


def hosted():
    """The hosted prototype's page folder (annotate-proto/env.sh: DEST=$ROOT/reviews/$SLUG)."""
    from agent_annotate.proto_data.replaced import PROTO_ROOT
    env = PROTO_ROOT / "env.sh"
    if not env.is_file():
        return None
    v = dict(re.findall(r"^(?:export )?(ROOT|SLUG|DEST)=(\S+)", env.read_text(), re.M))
    return Path(v["DEST"].replace("$ROOT", v["ROOT"]).replace("$SLUG", v["SLUG"]))


LIVE = [Path.home() / "projects/fastlane-drive/reviews/fld-admin-meeting", Path.home() / "projects/FastLane Drive/planning/operations/usage-audit-2026-11-06/page",
        Path.home() / "projects/rebex/reviews/rebex-policies"]


def test_the_hosted_prototypes_saves_stay_under_its_root(monkeypatch):
    from agent_annotate.proto_data.replaced import PROTO_ROOT
    monkeypatch.delenv("ANNOTATE_PROTO_ROOT")
    dest = hosted()
    for page in ([dest] if dest else []) + [PROTO_ROOT / "reviews/fld-proto", PROTO_ROOT / "reviews/proto-rebex"]:
        assert PROTO_ROOT in pub.guard(page / "comments.json").parents
    for folder in LIVE + [PROTO_ROOT.parent / "projects/agent-annotate/reviews/x", Path("/Volumes/x")]:
        try:
            pub.guard(folder / "comments.json")
        except PermissionError:
            continue
        raise AssertionError(f"{folder} was allowed")


def test_the_store_layer_has_no_published_hook(tmp_path, monkeypatch):
    """P1: main's _store_signature, _v2_load and _v2_save win; a flagged page saves as any page does."""
    import inspect

    from agent_annotate.sync_server import AnnotateHandler
    for f in (AnnotateHandler._store_signature, AnnotateHandler._v2_load, AnnotateHandler._v2_save, AnnotateHandler._write_hot):
        assert "proto" not in inspect.getsource(f) and "published" not in inspect.getsource(f), f
    page, proto = meeting(tmp_path, monkeypatch)
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.setenv("ANNOTATE_PROTO_ROOT", str(tmp_path / "elsewhere"))
    h = handler(proto)
    h._v2_save(h._v2_load())  # no guard in the save path any more


def test_policies_notes_by_the_readers_line_numbers(tmp_path, register):
    html, page = published(tmp_path)
    root = tmp_path / "rebex"
    (root / "reviews").mkdir(parents=True)
    page.rename(root / "reviews" / "rebex-policies")
    (root / "reviews" / "rebex-policies" / "current.html").write_text(html)
    (root / "reviews" / "rebex-policies" / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {"tbl:kept:row:first": [RELEASED[2]]}, "archived": {}}))
    register(root / "reviews" / "rebex-policies", public_url="https://h.test/annotate/reviews/rebex-policies/")
    proto = tmp_path / "copy"
    name_pages(proto, tabs=[("policies", "Policies", "https://h.test/annotate/reviews/rebex-policies/")])
    (n,) = reference.notes(proto)
    b = links.html_blocks(html, reference._kept_src("policies", root / "reviews" / "rebex-policies"))
    i = next(i for i, x in enumerate(b) if x[0] == "tbl")
    assert n["a"] == f"ref:policies~x~{i}~r1~p2"


def test_go_to_it_keeps_an_earlier_revision_for_a_row_and_a_cell_picture():
    src = re.search(r"const m = (/\^ref:.*?/)\.exec\(a \|\| ''\), x = m && xOf", REF).group(1)
    rx = re.compile(src[1:-1].replace("\\/", "/"))
    for k in ("ref:plan~v1~4", "ref:plan~v1~4~r2", "ref:plan~v1~4~r2~p1"):
        assert rx.fullmatch(k).group(2) == "v1", k
    assert rx.fullmatch("ref:lib~c~3").group(2) == "c"


def test_a_kept_document_links_to_its_own_page_for_notes(tmp_path, monkeypatch):
    """P1 (decision 2): "Open its page to comment" opens the meeting's own page, found in the page registry (read only)."""
    page, proto = meeting(tmp_path, monkeypatch)
    (m,) = [d for d in links.kept(proto) if d["id"] == "admin-meeting"]
    assert m["url"] == URL
    js = (Path(__file__).resolve().parents[2] / "src/agent_annotate/web/proto/links.js").read_text()
    assert "Open its page to comment" in js and "Write a note</button>${apprBtn" not in js
