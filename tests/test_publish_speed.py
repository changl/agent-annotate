"""Publish skips repeated work (agent-annotate-mac5) without ever serving a stale page."""

import json
import os
import struct
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from review_fixtures import complete
from test_pagegen_images import png, write

from agent_annotate import long_pages, page_names, pagegen, sync_server
from agent_annotate.images import image_size
from agent_annotate.pagegen import ImageStore, generate


# ── sips: an image it cannot shrink is tried once per content, options, sips and annotate version ──
@pytest.fixture
def sips(tmp_path, monkeypatch):
    """A sips that halves `small*` screenshots and makes every other one bigger; `fail` makes it exit 1."""
    binary = tmp_path / "bin" / "sips"
    write(binary, b"#!/bin/sh\n")
    calls, real = [], long_pages.subprocess.run
    state = {"fail": False}

    def run(command, **kwargs):
        if command[0] != str(binary):
            return real(command, **kwargs)
        name = Path(command[-3]).name.split("-", 1)[1]  # assets/<hash>-wide.png
        calls.append(name)
        if state["fail"]:
            return type("Done", (), {"returncode": 1})()
        data = Path(command[-3]).read_bytes()
        Path(command[-1]).write_bytes(data[:len(data) // 2] if name.startswith("small") else data + data)
        return type("Done", (), {"returncode": 0})()
    monkeypatch.setattr(long_pages.shutil, "which", lambda name: str(binary))
    monkeypatch.setattr(long_pages.subprocess, "run", run)
    return {"calls": calls, "binary": binary, "state": state}


SECTIONS = {"Board": "The board.\n\n![Board](shots/wide.png)", "Map": "The map.\n\n![Map](shots/small-map.png)"}


def source(directory: Path, sections: dict, version: str, title="Long") -> Path:
    body = "".join(f"## {name}\n\n{text}\n\n" for name, text in sections.items())
    path = directory / f"{version}.md"
    path.write_text(f"---\ntitle: {title}\nversion: {version}\nother_files_required: none\n---\n\n{body}",
                    encoding="utf-8")
    return path


def shots(directory: Path, rgb=(200, 210, 230)) -> None:
    write(directory / "shots" / "wide.png", png(2400, 1600, rgb))
    write(directory / "shots" / "small-map.png", png(2000, 1400))


def test_a_screenshot_sips_cannot_shrink_is_tried_once(tmp_path, sips):
    shots(tmp_path)
    slug = tmp_path / "slug"
    generate(source(tmp_path, SECTIONS, "v1"), slug)
    complete(slug)
    assert sorted(sips["calls"]) == ["small-map.png", "wide.png"]
    html = (slug / "versions" / "v1.html").read_text()
    assert html.count('class="aa-full"') == 1  # the bigger copy was refused: wide.png shows itself
    assert [p.name for p in (slug / ".preview-larger").iterdir()] and not list(slug.glob("assets/preview/.*"))
    generate(source(tmp_path, SECTIONS, "v2"), slug)
    complete(slug)
    assert len(sips["calls"]) == 2  # neither ran again: one has a preview, one is noted
    assert (slug / "versions" / "v2.html").read_text().count('class="aa-full"') == 1


def test_a_failed_sips_run_is_not_noted(tmp_path, sips):
    shots(tmp_path)
    slug = tmp_path / "slug"
    sips["state"]["fail"] = True
    generate(source(tmp_path, SECTIONS, "v1"), slug)
    complete(slug)
    assert not (slug / ".preview-larger").exists()
    sips["state"]["fail"] = False
    generate(source(tmp_path, SECTIONS, "v2"), slug)
    complete(slug)
    assert sorted(sips["calls"]) == ["small-map.png", "small-map.png", "wide.png", "wide.png"]


def test_another_sips_or_annotate_version_tries_again(tmp_path, sips, monkeypatch):
    shots(tmp_path)
    slug = tmp_path / "slug"
    generate(source(tmp_path, SECTIONS, "v1"), slug)
    complete(slug)
    os.utime(sips["binary"], ns=(1, 1))  # a macOS update replaces sips
    generate(source(tmp_path, SECTIONS, "v2"), slug)
    complete(slug)
    assert sips["calls"].count("wide.png") == 2
    import agent_annotate
    monkeypatch.setattr(agent_annotate, "__version__", "99.0.0")
    generate(source(tmp_path, SECTIONS, "v3"), slug)
    complete(slug)
    assert sips["calls"].count("wide.png") == 3


# ── stale-page checks: a warm build after each kind of change equals a cold build of the same input ──
def build(slug: Path, src_dir: Path, sections: dict, version: str, title="Long") -> str:
    generate(source(src_dir, sections, version, title), slug)
    complete(slug)
    return (slug / "versions" / f"{version}.html").read_text()


@pytest.mark.parametrize("change", ["section", "settings", "image", "version"])
def test_a_warm_publish_after_a_change_equals_a_cold_one(tmp_path, sips, monkeypatch, change):
    first, second = tmp_path / "src1", tmp_path / "src2"
    shots(first)
    shots(second)
    sections, title = dict(SECTIONS), "Long"
    if change == "section":
        sections["Map"] = "The map, redrawn.\n\n![Map](shots/small-map.png)"
    elif change == "settings":
        title = "Long, renamed"
    elif change == "image":
        shots(second, rgb=(10, 20, 30))
    warm_slug, cold_slug = tmp_path / "warm" / "page", tmp_path / "cold" / "page"
    build(warm_slug, first, SECTIONS, "v1")  # warm: notes, previews and the render cache from v1
    if change == "version":
        import agent_annotate
        monkeypatch.setattr(agent_annotate, "__version__", "99.0.0")
    warm = build(warm_slug, second, sections, "v2", title)
    assert sips["calls"].count("wide.png") == (2 if change in ("image", "version") else 1)
    build(cold_slug, first, SECTIONS, "v1")
    for note in cold_slug.glob(".preview-larger/*"):
        note.unlink()
    pagegen.inline.cache_clear()
    assert warm == build(cold_slug, second, sections, "v2", title)


# ── image sizes come from the first bytes, the same as from the whole file ──
def jpeg_with_big_exif(orientation: int) -> bytes:
    tiff = b"II" + struct.pack("<HI", 42, 8) + struct.pack("<H", 1) \
        + struct.pack("<HHIHH", 0x0112, 3, 1, orientation, 0) + b"\x00" * 4
    app1 = b"Exif\x00\x00" + tiff + b"\x00" * 9000  # the frame size starts past the first 4 KB
    return (b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
            + b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 400, 800) + b"\x00" * 12)


def test_a_page_image_size_from_its_header_equals_the_whole_file(tmp_path):
    page = tmp_path / "page"
    files = {"assets/wide.png": png(2400, 1600), "assets/photo.jpg": jpeg_with_big_exif(6),
             "assets/flat.jpg": jpeg_with_big_exif(1)}
    for rel, data in files.items():
        write(page / rel, data)
    images = ImageStore(tmp_path / "src", page)
    for rel, data in files.items():
        assert images.resolve(rel) == (rel, image_size(data))
    assert images.resolve("assets/photo.jpg")[1] == (400, 800)  # the quarter turn past 4 KB still counts
    assert not images.staged


def test_an_outside_image_is_still_staged_whole(tmp_path):
    data = jpeg_with_big_exif(1)
    write(tmp_path / "src" / "shots" / "photo.jpg", data)
    images = ImageStore(tmp_path / "src", tmp_path / "page")
    src, size = images.resolve("shots/photo.jpg")
    assert size == image_size(data) and images.staged[src[len("assets/"):]] == data


def test_a_page_image_size_is_noted_and_read_again_after_any_write(tmp_path, monkeypatch):
    page = tmp_path / "page"
    shot = write(page / "assets" / "a.png", png(1440, 900))
    first = ImageStore(tmp_path / "src", page)
    assert first.resolve("assets/a.png") == ("assets/a.png", (1440, 900))
    first.copy_into(page)
    assert not (page / pagegen.IMAGE_SIZES).exists()  # noted only once the publish succeeds
    first.save_notes()
    assert (page / pagegen.IMAGE_SIZES).is_file() and not list(page.glob("assets/.*"))
    opened, real_open = [], Path.open
    monkeypatch.setattr(Path, "open", lambda self, *a, **k: opened.append(self.name) or real_open(self, *a, **k))
    assert ImageStore(tmp_path / "src", page).resolve("assets/a.png") == ("assets/a.png", (1440, 900))
    assert "a.png" not in opened  # the noted size, file unread
    before = os.stat(shot)
    shot.write_bytes(png(390, 844))
    os.utime(shot, ns=(before.st_atime_ns, before.st_mtime_ns))  # same mtime: the ctime still moves
    assert ImageStore(tmp_path / "src", page).resolve("assets/a.png") == ("assets/a.png", (390, 844))
    assert "a.png" in opened


def test_light_images_notes_each_image_and_reads_it_again_after_any_write(tmp_path, sips, monkeypatch):
    page = tmp_path / "page"
    shot = write(page / "assets" / "0a1b-small-a.png", png(2400, 1600))
    markup = '<p><img src="assets/0a1b-small-a.png" alt="A"></p>'
    hashed, real = [], long_pages._facts
    monkeypatch.setattr(long_pages, "_facts", lambda data: hashed.append(len(data)) or real(data))

    def lighten():
        notes = long_pages.ImageNotes(page)
        out = long_pages.light_images(markup, page, notes)
        notes.save()
        return out
    first = lighten()
    assert (page / long_pages.IMAGE_FACTS).is_file() and len(hashed) == 1 and 'class="aa-full"' in first
    assert lighten() == first and len(hashed) == 1  # noted: not read again
    before = os.stat(shot)
    shot.write_bytes(png(2400, 1600, (10, 20, 30)))
    os.utime(shot, ns=(before.st_atime_ns, before.st_mtime_ns))  # same mtime: the ctime still moves
    again = lighten()
    assert len(hashed) == 2 and again != first  # new bytes: a new IMG id and preview
    (page / long_pages.IMAGE_FACTS).rename(tmp_path / "notes")
    assert lighten() == again  # the same as with no notes at all


def test_a_truncated_page_image_is_refused_as_before(tmp_path):
    page = tmp_path / "page"
    write(page / "assets" / "cut.jpg", jpeg_with_big_exif(1)[:5000])
    with pytest.raises(pagegen.PageGenError, match="not a readable PNG"):
        ImageStore(tmp_path / "src", page).resolve("assets/cut.jpg")


# ── a frozen page name writes the meta file as before (review case 8: files and page.db rows as main) ──
def test_a_frozen_name_writes_the_meta_file_as_before(tmp_path):
    meta = tmp_path / "current.meta.json"
    meta.write_text('{"name":"Frozen"}\n')
    assert page_names.set_page_name(tmp_path, initial_name="Other") == "Frozen"
    assert meta.read_text() == json.dumps({"name": "Frozen"}, indent=2)
    assert (tmp_path / "current.meta.json.lock").exists()
    assert page_names.set_page_name(tmp_path, "Renamed") == "Renamed"  # an explicit title still writes


def test_a_page_without_a_name_still_gets_one(tmp_path):
    (tmp_path / "current.meta.json").write_text('{"current": "v1"}')
    assert page_names.set_page_name(tmp_path, initial_name="First") == "First"
    assert json.loads((tmp_path / "current.meta.json").read_text()) == {"current": "v1", "name": "First"}


# ── the server's warm-up waits for a command's writes to settle ──
def test_the_warm_up_waits_until_writes_settle(tmp_path, monkeypatch):
    watched = tmp_path / "comments.json"
    watched.write_text("0")
    reads = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b""
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: reads.append(request.full_url) or Answer())
    stop = threading.Event()
    warm = threading.Thread(target=sync_server._warm_after_change, args=(1, "", [watched], .2, stop), daemon=True)
    warm.start()
    try:
        for n in range(20):  # a write every 20 ms for 0.4 s: still mid-command
            watched.write_text("y" * (n + 2))
            stop.wait(.02)
        assert reads == []
        stop.wait(.6)
        assert len(reads) == len(sync_server._WARM_ROUTES)  # settled: one warm-up, after the last write
        reads.clear()
        for n in range(80):  # writes that never stop are warmed after 6 intervals anyway
            watched.write_text("x" * (n + 30))
            stop.wait(.02)
        assert reads
    finally:
        stop.set()
        warm.join(timeout=2)


def test_a_running_publish_holds_the_warm_up_until_it_ends(tmp_path, monkeypatch):
    from agent_annotate.store import publish_running, publishing
    watched = tmp_path / "comments.json"
    watched.write_text("0")
    reads = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b""
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: reads.append(request.full_url) or Answer())
    stop = threading.Event()
    warm = threading.Thread(target=sync_server._warm_after_change, args=(1, "", [watched], .05, stop),
                            kwargs={"page": tmp_path}, daemon=True)
    assert not publish_running(tmp_path)
    with publishing(tmp_path), publishing(tmp_path):  # two publishes at once: neither waits
        assert publish_running(tmp_path)
        warm.start()
        stop.wait(.1)
        watched.write_text("changed")
        stop.wait(.6)  # settled long ago, and past the steady-write cap
        assert reads == []
    try:
        assert not publish_running(tmp_path)
        stop.wait(.4)
        assert len(reads) == len(sync_server._WARM_ROUTES)  # warmed once the publish ended
    finally:
        stop.set()
        warm.join(timeout=2)


def test_publish_takes_the_lock_on_a_live_page_only(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from agent_annotate import consolidate, store
    seen = []
    monkeypatch.setattr(pagegen, "_cmd_new", lambda args: seen.append(store.publish_running(args.slug_dir)) or 0)
    page = tmp_path / "page"
    page.mkdir()
    pagegen.cmd_new(SimpleNamespace(slug_dir=str(page), example=False))
    assert seen == [True] and not store.publish_running(page) and not list(page.iterdir())  # no lock file
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    (frozen / consolidate.ARCHIVE_MARKER).write_text("{}")
    pagegen.cmd_new(SimpleNamespace(slug_dir=str(frozen), example=False))
    assert seen == [True, False]
    pagegen.cmd_new(SimpleNamespace(slug_dir=str(tmp_path / "new"), example=False))  # no folder yet: no lock
    assert seen == [True, False, False]


# ── taken numbers: asked twice per publish, read once while nothing changed ──
def test_taken_numbers_reread_whatever_changed(tmp_path, monkeypatch):
    slug = tmp_path / "page"
    (slug / ".review-drafts").mkdir(parents=True)
    store_file = slug / "comments.json"

    def comments(*numbers):
        store_file.write_text(json.dumps({"schema_version": 2, "archived": {}, "anchors": {
            f"d:q{n}": [{"id": f"c{n}", "number": n, "created_at": "2026-12-01T00:00:00Z"}] for n in numbers}}))
    comments(1, 2)
    reads = []
    original = pagegen._read_taken_numbers
    monkeypatch.setattr(pagegen, "_read_taken_numbers", lambda *a: reads.append(a) or original(*a))
    assert pagegen._taken_numbers(slug, "v2") == {1, 2}
    assert pagegen._taken_numbers(slug, "v2") == {1, 2} and len(reads) == 1  # unchanged: read once
    comments(1, 2, 7)
    assert pagegen._taken_numbers(slug, "v2") == {1, 2, 7} and len(reads) == 2
    (slug / ".review-drafts" / "v3.json").write_text(json.dumps({"reserved": [9]}))
    assert pagegen._taken_numbers(slug, "v2") == {1, 2, 7, 9} and len(reads) == 3
    (slug / ".review-drafts" / "v2.json").write_text(json.dumps({"reserved": [11]}))  # its own draft never counts
    assert pagegen._taken_numbers(slug, "v2") == {1, 2, 7, 9}
    assert pagegen._taken_numbers(slug, "v4") == {1, 2, 7, 9, 11}  # another version asks anew


# ── approved plans: an archive publish asks for them per archive, read once while nothing changed ──
def test_approved_plans_reread_whatever_changed_and_hand_out_copies(tmp_path, monkeypatch):
    from agent_annotate import categories
    page = tmp_path / "page"
    page.mkdir()

    def comments(**plans):
        (page / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {}, "approved_plans": plans}))
    comments(p1={"title": "One", "history": []})
    reads = []
    original = categories._comments
    monkeypatch.setattr(categories, "_comments", lambda d: reads.append(d) or original(d))
    first = categories._approved_plans(page)
    assert first == {"p1": {"title": "One", "history": []}}
    first["p1"]["history"].append("a caller's change")
    assert categories._approved_plans(page) == {"p1": {"title": "One", "history": []}} and len(reads) == 1
    comments(p1={"title": "One", "history": []}, p2={"title": "Two", "history": []})
    assert set(categories._approved_plans(page)) == {"p1", "p2"} and len(reads) == 2
    (page / ".cold").mkdir()
    (page / ".cold" / "1.json").write_text("{}")  # a new cold generation file: asked anew
    categories._approved_plans(page)
    assert len(reads) == 3


# ── render: the second pass reuses the prepass's prose only where it reads the same ──
def two_pass(meta, blocks, images, numbers):
    """render() as it was: a prepass, then every block rendered again."""
    title = meta.get("title", "")
    pre = pagegen.Renderer(title, skip_cards=True, images=images)
    pre.run(blocks)
    r = pagegen.Renderer(title, structural=set(pre.used), images=images, ask_numbers=numbers)
    r.run(blocks)
    for card in r.cards:
        if card.get("source_kind") == "ask":
            for item in card["decision_request"]["evidence"]:
                item["label"] = (r.registry.get(item["anchor"]) or {}).get("name") or item["label"]
    return r.canvas, r.registry, r.cards


AWKWARD = """```ask
Keep the intro?
+ Keep: it stays.
- Drop: it goes.
```

## Overview

First words. The ask above opened an Overview section in the second pass only.

## Other

![Home](shots/a.png)

![Home](shots/b.png)

## Overview 2

| Screen | Built |
|---|---|
| Review | Wide ![Built](shots/a.png) |
| Review | Broken ![x](shots/missing.png) |

```cards
[{"anchor_id": "tbl:overview-2:row:review", "decision_request": {"prompt": "Row ok?", "evidence": [{"label": "Row", "anchor": "tbl:overview-2:row:review"}]}},
 {"anchor_id": "s:later:p1", "decision_request": {"prompt": "Later ok?", "evidence": [{"label": "Later", "anchor": "s:later:p1"}]}},
 {"decision_request": {"prompt": "Plain?", "evidence": [{"label": "Top", "anchor": "s:overview"}]}}]
```

## Later

Later words.

- one
- two

```details
More
Hidden words.

![Home](shots/a.png)
```

kpi: 3 | open | warn
kpi: 5 | done | ok

```compare
title: Board
current: shots/a.png | Today
proposed: shots/b.png | New
```

```ask
#5 Ship it?
+ Ship: it ships.
- Hold: it waits.
see: cmp:board
```

## Overview

Third overview, after cards took anchors.

```python
print("code")
```
"""


def test_render_reuses_the_prepass_only_where_it_matches_two_passes(tmp_path, monkeypatch):
    write(tmp_path / "shots" / "a.png", png(1440, 900))
    write(tmp_path / "shots" / "b.png", png(390, 844))
    body = AWKWARD
    tried, original = [], pagegen.Renderer._replayed
    monkeypatch.setattr(pagegen.Renderer, "_replayed",
                        lambda self, entry: tried.append((entry is not None, original(self, entry))) or tried[-1][1])
    for title in ("Awkward", "Overview", ""):
        meta = {"title": title}
        blocks = pagegen.parse_blocks(body)
        want_images = ImageStore(tmp_path, tmp_path / "page")
        want = two_pass(meta, blocks, want_images, [41, 42])
        pagegen.inline.cache_clear()
        got_images = ImageStore(tmp_path, tmp_path / "page")
        got = pagegen.render(meta, pagegen.parse_blocks(body), got_images, [41, 42])
        assert got[0] == want[0]
        assert list(got[1].items()) == list(want[1].items())
        assert got[2] == want[2]
        assert got_images.warnings == want_images.warnings and got_images.warnings  # the broken cell warns twice
        assert sorted(got_images.staged) == sorted(want_images.staged)
    assert (True, True) in tried and (True, False) in tried  # reused where it matched, rendered where it did not


# ── the PR #244 review's cases ──
def test_repeated_headings_cost_each_anchor_one_step(monkeypatch):  # speed: 2,600 repeated headings
    checks = []

    class Counted(set):
        def __contains__(self, item):
            checks.append(1)
            return super().__contains__(item)
    init = pagegen.Renderer.__init__

    def counted_init(self, *a, **k):
        init(self, *a, **k)
        self.used = Counted()
    monkeypatch.setattr(pagegen.Renderer, "__init__", counted_init)
    n = 2600
    _, registry, _ = pagegen.render({"title": "R"}, pagegen.parse_blocks("## Repeat\n\n" * n))
    assert list(registry) == ["s:repeat", *(f"s:repeat-{k}" for k in range(2, n + 1))]
    assert len(checks) < 10 * n  # every suffix walked again per heading: millions


def test_a_replaced_sips_of_the_same_size_and_mtime_tries_again(tmp_path, sips):  # stale_sips
    shots(tmp_path)
    slug = tmp_path / "slug"
    build(slug, tmp_path, SECTIONS, "v1")
    binary, before = sips["binary"], os.stat(sips["binary"])
    copy = write(binary.with_name("next"), binary.read_bytes())
    os.utime(copy, ns=(before.st_atime_ns, before.st_mtime_ns))
    os.replace(copy, binary)  # a new file: only its inode and ctime differ
    build(slug, tmp_path, SECTIONS, "v2")
    assert sips["calls"].count("wide.png") == 2


def test_a_folder_link_repointed_mid_build_names_the_file_it_read(tmp_path):  # path_move
    page = tmp_path / "page"
    for folder, size in (("old", (80, 40)), ("new", (40, 80))):
        for name in ("a.png", "b.png"):
            write(page / "assets" / folder / name, png(*size))
    (page / "assets" / "shots").symlink_to("old", target_is_directory=True)
    images = ImageStore(tmp_path / "src", page)
    assert images.resolve("assets/shots/a.png") == ("assets/old/a.png", (80, 40))
    (page / "assets" / "next").symlink_to("new", target_is_directory=True)
    os.replace(page / "assets" / "next", page / "assets" / "shots")
    assert images.resolve("assets/shots/b.png") == ("assets/new/b.png", (40, 80))


def test_a_warm_read_steps_aside_while_a_publish_runs(tmp_path):  # warm_lock
    from agent_annotate.store import publishing
    page = tmp_path / "page"
    page.mkdir()
    httpd = sync_server.ReviewHTTPServer(("127.0.0.1", 0), sync_server.make_handler(page))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def status(**headers):
        request = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}/api/capabilities", headers=headers)
        try:
            with opener.open(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            exc.close()
            return exc.code
    warm = {"X-Annotate-Warm": sync_server._WARM_TOKEN}
    try:
        with publishing(page):
            assert status(**warm) == 423 and status() == 200  # the warm-up waits; the reviewer's read does not
        assert status(**warm) == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_publish_never_waits_for_a_warm_response(tmp_path):  # warm_lock, the other ordering
    from agent_annotate.store import publish_running
    page = tmp_path / "page"
    page.mkdir()
    held, paused, resume = [], threading.Event(), threading.Event()

    class Handler(sync_server.make_handler(page)):
        def _do_get(self):
            held.append(publish_running(page))  # the warm work runs with the page folder taken
            return super()._do_get()

        def _respond(self, *args, **kwargs):
            paused.set()
            assert resume.wait(5)
            return super()._respond(*args, **kwargs)
    httpd = sync_server.ReviewHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    request = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}/api/capabilities",
                                     headers={"X-Annotate-Warm": sync_server._WARM_TOKEN})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    warm = threading.Thread(target=lambda: opener.open(request, timeout=10).read(), daemon=True)
    try:
        warm.start()
        assert paused.wait(5)
        assert held == [True] and not publish_running(page)  # free while the response waits
    finally:
        resume.set()
        warm.join(10)
        httpd.shutdown()
        httpd.server_close()


def test_the_warm_up_tries_again_when_a_publish_began_after_its_check(tmp_path, monkeypatch):  # warm_lock
    import io
    watched = tmp_path / "comments.json"
    watched.write_text("0")
    reads = []

    def urlopen(request, timeout):
        reads.append(request.headers.get("X-annotate-warm"))
        if len(reads) == 1:
            raise urllib.error.HTTPError(request.full_url, 423, "Locked", {}, None)
        return io.BytesIO()
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    stop = threading.Event()
    warm = threading.Thread(target=sync_server._warm_after_change, args=(1, "", [watched], .05, stop), daemon=True)
    warm.start()
    try:
        stop.wait(.1)
        watched.write_text("changed")
        stop.wait(.6)
        assert len(reads) == 1 + len(sync_server._WARM_ROUTES)  # refused once, then warmed in full
        assert set(reads) == {sync_server._WARM_TOKEN}  # every warm read says so
    finally:
        stop.set()
        warm.join(timeout=2)


OWN = {"Board": "![Board](assets/0-wide.png)", "Map": "![Map](assets/0-small-map.png)"}  # the page's own


def test_notes_are_replaced_whole_never_rewritten_in_place(tmp_path, sips):  # concurrent_notes, _preview
    slug = tmp_path / "slug"
    shots(slug / "assets")
    for shot in (slug / "assets" / "shots").iterdir():
        shot.rename(slug / "assets" / f"0-{shot.name}")
    build(slug, tmp_path, OWN, "v1")
    notes = [slug / pagegen.IMAGE_SIZES, slug / long_pages.IMAGE_FACTS, *(slug / ".preview-larger").iterdir()]
    held = [(path.open("rb"), path.read_bytes()) for path in notes]
    for shot in slug.glob("assets/0-*.png"):
        shot.write_bytes(shot.read_bytes())  # new stamps: every note is written again
    os.utime(sips["binary"], ns=(1, 1))
    build(slug, tmp_path, OWN, "v2")
    for (fh, before), path in zip(held, notes, strict=True):
        with fh:
            assert fh.read() == before  # a reader mid-way keeps the whole old note
        assert path.read_bytes() != before
        json.loads(path.read_bytes())


def test_notes_keep_only_the_images_the_page_shows(tmp_path, sips):  # churn
    slug = tmp_path / "slug"
    for i in range(3):
        shot = write(slug / "assets" / f"{i}-wide.png", png(2400, 1600, (i, i, i)))  # a new screenshot each round
        build(slug, tmp_path, {"Board": f"![Board](assets/{shot.name})"}, f"v{i + 1}")
        shot.rename(tmp_path / shot.name)  # and the last one gone
        counts = [len(json.loads((slug / name).read_text())) for name in (pagegen.IMAGE_SIZES, long_pages.IMAGE_FACTS)]
        assert counts + [len(list((slug / ".preview-larger").iterdir()))] == [1, 1, 1]


def test_a_refused_publish_leaves_the_notes_alone(tmp_path, sips):  # frozen_and_refused
    shots(tmp_path)
    slug = tmp_path / "slug"
    with pytest.raises(pagegen.PageGenError):
        generate(source(tmp_path, SECTIONS, "v1"), slug, fixes="v0")
    assert sips["calls"] and not [p for p in (pagegen.IMAGE_SIZES, long_pages.IMAGE_FACTS, ".preview-larger")
                                  if (slug / p).exists()]


def test_an_unreadable_note_is_a_miss(tmp_path, sips):  # damaged_note
    shots(tmp_path)
    slug = tmp_path / "slug"
    build(slug, tmp_path, SECTIONS, "v1")
    for note in [slug / pagegen.IMAGE_SIZES, slug / long_pages.IMAGE_FACTS, *(slug / ".preview-larger").iterdir()]:
        note.write_bytes(b"\xff")
    assert build(slug, tmp_path, SECTIONS, "v2").count('class="aa-full"') == 1
    assert sips["calls"].count("wide.png") == 2
