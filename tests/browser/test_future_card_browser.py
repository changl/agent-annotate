"""The future version's card fixes in today's page (round 23), in a real headless Chrome."""

import json
import struct
import zlib

import pytest
from review_fixtures import complete
from test_keep_drafts import _directory, _session

playwright = pytest.importorskip("playwright.sync_api")

from agent_annotate.pagegen import generate  # noqa: E402


def _png(path, w=64, h=40):
    """A generated picture: grey and white bands, nothing from a real screen."""
    rows = b"".join(b"\0" + bytes([0xD0 if (y // 10) % 2 else 0xF4] * 3 * w) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))  # noqa: E731
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _picture_page(tmp_path):
    """Two cards: #1 carries its own picture (decision_request.card.pics); #2 cites a section with a picture."""
    directory = tmp_path / "review"
    _png(tmp_path / "sheet.png")
    cards = [{"number": n, "anchor_id": f"d:q{n}", "text": prompt, "decision_request": dict(
        prompt=prompt, recommendation="accept", options=[{"id": "accept", "label": "Approve"}, {"id": "reject", "label": "Not yet"}],
        evidence=[{"anchor": anchor, "label": "Checks"}], **extra)}
        for n, prompt, anchor, extra in ((1, "Approve the new sheet?", "s:checks:p1", {}), (2, "Approve the checks?", "s:checks", {}))]
    (tmp_path / "review.md").write_text(
        "---\ntitle: Pictures\nversion: v1\nfull_plan: true\nother_files_required: none\n---\n"
        "\n## Checks\n\nBuild passed on both machines.\n\n![The sheet](sheet.png)\n\n## Questions for Chang\n\n```cards\n"
        + json.dumps(cards) + "\n```\n")
    generate(tmp_path / "review.md", directory)
    complete(directory)
    (directory / "attachments").mkdir(exist_ok=True)
    _png(directory / "attachments" / "proof.png", 80, 50)
    created = "2026-10-02T10:00:00Z"
    store = {"schema_version": 2, "archived": {}, "anchors": {}}
    for card in cards:
        dr = dict(card["decision_request"], requested_at=created)
        if card["number"] == 1:
            dr["card"] = {"pics": [{"src": "attachments/proof.png", "w": 80, "h": 50, "cap": "The proof"}]}
        store["anchors"][card["anchor_id"]] = [dict(card, decision_request=dr, id=f"q-{card['number']}",
                                                    author="agent:test", created_at=created, version="v1", status="open")]
    (directory / "comments.json").write_text(json.dumps(store))
    return directory


WIDE = ("| Who | Member | Test-app invitation | Booking | Email to you | Notes |\n|---|---|---|---|---|---|\n"
        "| A person with a long name | member-0001-0002-0003 | sent-2026-12-08T17:18:00Z-via-email-and-text | two places, Friday | "
        "a-very-long-address-without-spaces@example.com | https://example.com/a/very/long/path/that/never/breaks/anywhere |\n"
        "| `annotate ask --from cards.json --project long-project-name` | **bold-words-without-any-spaces-at-all** | x | y | z | w |\n")


def test_no_table_scrolls_sideways_on_a_phone(tmp_path):
    """The standing rule: nothing scrolls sideways at any width; tables wrap (round 23, from the future demo at 390)."""
    directory = tmp_path / "review"
    (tmp_path / "review.md").write_text("---\ntitle: Tables\nversion: v1\nfull_plan: true\nother_files_required: none\n---\n"
                                        "\n## Checks\n\nBuild passed.\n\n" + WIDE)
    generate(tmp_path / "review.md", directory)
    complete(directory)
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": {}, "archived": {}}))
    with _session(tmp_path, directory) as (page, _base, _):
        for width in (320, 390, 768, 1024):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_timeout(200)
            sizes = page.frame_locator("#content-frame").locator("body").evaluate(
                "() => [...document.querySelectorAll('.aa table')].map(t => { const b = t.closest('.wrap') || t.parentElement;"
                " return [b.scrollWidth, b.clientWidth]; }).concat([[document.documentElement.scrollWidth, innerWidth]])")
            assert all(s <= c + 1 for s, c in sizes), (width, sizes)


def test_each_answer_stores_its_meter(tmp_path):
    directory = _picture_page(tmp_path)
    with _session(tmp_path, directory) as (page, _base, _):
        card = page.locator('#comment-list .citem[data-comment-id="q-1"]')
        card.locator(".decision-btn").first.click()  # a choice: one click
        words = page.locator('#comment-list .citem[data-comment-id="q-2"] .decision-say-ta')
        words.click()
        words.press_sequentially("Fine")  # words alone: the answer goes at Send
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        for _ in range(50):
            meters = {cid: (_stored(directory, cid).get("decision") or {}).get("meter") for cid in ("q-1", "q-2")}
            if all(meters.values()):
                break
            page.wait_for_timeout(100)
        assert meters["q-1"]["clicks"] == 1 and meters["q-1"]["keys"] == 0, meters
        assert meters["q-2"]["clicks"] == 1 and meters["q-2"]["keys"] == 4, meters
        assert all(m["opened_at"] <= m["answered_at"] for m in meters.values())


def test_the_agents_picture_is_drawn_on_the_card(tmp_path):
    directory = _picture_page(tmp_path)
    loaded = "img => img.complete && img.naturalWidth > 0"
    with _session(tmp_path, directory) as (page, _base, _):
        own = page.locator('#comment-list .citem[data-comment-id="q-1"] .decision-pics img')
        own.wait_for()
        assert own.count() == 1 and own.get_attribute("alt") == "The proof"
        page.wait_for_function(f"() => [...document.querySelectorAll('#comment-list [data-comment-id=\"q-1\"] .decision-pics img')].every({loaded})")
        cited = page.locator('#comment-list .citem[data-comment-id="q-2"] .decision-pics img')
        cited.wait_for()
        assert cited.get_attribute("alt") == "The sheet"
        strip = page.frame_locator("#content-frame").locator('[data-strip-item="q-1"] .annotate-decision-pics img')
        strip.wait_for()
        assert strip.evaluate(loaded)


def _stored(directory, cid):
    store = json.loads((directory / "comments.json").read_text())
    return next(c for area in ("anchors", "archived") for items in (store.get(area) or {}).values()
                for c in items if c["id"] == cid)


def test_one_close_in_place_of_resolve_archive_and_the_menu(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _base, _):
        assert page.locator('#comment-list [data-action="menu"], #comment-list .citem-menu').count() == 0
        card = page.locator('#comment-list .citem[data-comment-id="question-11"]')
        acts = card.locator(".citem-acts button")
        assert acts.all_inner_texts() == ["Close"]
        acts.first.click()
        page.wait_for_function("() => !document.querySelector('#comment-list .citem.decision-required[data-comment-id=\"question-11\"]')")
        assert _stored(directory, "question-11")["status"] == "archived"
