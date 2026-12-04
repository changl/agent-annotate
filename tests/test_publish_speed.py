"""Publish skips repeated work (agent-annotate-mac5) without ever serving a stale page."""

import json
import os
import struct
import threading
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
    first = long_pages.light_images(markup, page)
    assert (page / long_pages.IMAGE_FACTS).is_file() and len(hashed) == 1 and 'class="aa-full"' in first
    assert long_pages.light_images(markup, page) == first and len(hashed) == 1  # noted: not read again
    before = os.stat(shot)
    shot.write_bytes(png(2400, 1600, (10, 20, 30)))
    os.utime(shot, ns=(before.st_atime_ns, before.st_mtime_ns))  # same mtime: the ctime still moves
    again = long_pages.light_images(markup, page)
    assert len(hashed) == 2 and again != first  # new bytes: a new IMG id and preview
    (page / long_pages.IMAGE_FACTS).rename(tmp_path / "notes")
    assert long_pages.light_images(markup, page) == again  # the same as with no notes at all


def test_a_truncated_page_image_is_refused_as_before(tmp_path):
    page = tmp_path / "page"
    write(page / "assets" / "cut.jpg", jpeg_with_big_exif(1)[:5000])
    with pytest.raises(pagegen.PageGenError, match="not a readable PNG"):
        ImageStore(tmp_path / "src", page).resolve("assets/cut.jpg")


# ── a frozen page name is not rewritten, so the server's warm-up stays asleep mid-publish ──
def test_a_frozen_name_leaves_the_meta_file_alone(tmp_path):
    meta = tmp_path / "current.meta.json"
    meta.write_text('{"name": "Frozen"}')
    before = os.stat(meta)
    assert page_names.set_page_name(tmp_path, initial_name="Other") == "Frozen"
    after = os.stat(meta)
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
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
    assert seen == [True] and not store.publish_running(page)
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    (frozen / consolidate.ARCHIVE_MARKER).write_text("{}")
    pagegen.cmd_new(SimpleNamespace(slug_dir=str(frozen), example=False))
    assert seen == [True, False] and not (frozen / store.PUBLISHING).exists()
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
