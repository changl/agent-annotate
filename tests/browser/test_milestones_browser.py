"""Round 20 Milestones on the real page: rows at the top of Review, opened rows, his marks and stops."""

import json
from datetime import datetime, timezone

import pytest
from milestone_beads import install, track_mock
from single_page import browser_page, feedback, history
from test_card_jump import page_dir  # noqa: F401  (fixture)
from test_card_layout import CHROME, _wait

from agent_annotate import milestones
from agent_annotate.project_state import save_project

playwright = pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

BOARD = "https://board.example.test/p/fld"


@pytest.fixture
def ms_page(tmp_path, page_dir, monkeypatch):  # noqa: F811
    install(tmp_path, monkeypatch)
    save_project(page_dir, {"title": "FastLane Drive (fixture)", "modules": [], "board": {
        "url": BOARD, "project": "fld", "label": "Beads", "prefix": "FLD", "dir": str(tmp_path)}})
    track_mock(page_dir, datetime.now(timezone.utc))
    return page_dir


def _rows(page):
    return page.locator("#milestones .ms .mr")


def _loaded(page):
    # Progress arrives after the rows, from the server's background bd read.
    _wait(lambda: _rows(page).count() == 5 and page.locator("#milestones .msb").count() == 5, page, timeout_ms=15_000)


# Contrast of each text against what is under it, colours read through a canvas (oklch, color-mix).
CONTRAST = r"""sel => {
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgb = s => { c.clearRect(0, 0, 1, 1); c.fillStyle = s; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data]; };
  const lum = ([r, g, b]) => [r, g, b].map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; })
    .reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
  const bg = el => { for (; el; el = el.parentElement) { const b = rgb(getComputedStyle(el).backgroundColor); if (b[3] > 250) return b; } return [255, 255, 255, 255]; };
  return [...document.querySelectorAll(sel)].filter(e => e.offsetParent && e.textContent.trim()).map(e => {
    const under = bg(e), fg = rgb(getComputedStyle(e).color), k = fg[3] / 255;  // translucent text, over what is under it
    const a = lum(fg.slice(0, 3).map((v, i) => v * k + under[i] * (1 - k))), b = lum(under);
    return [e.textContent.trim().slice(0, 30), Math.round((Math.max(a, b) + .05) / (Math.min(a, b) + .05) * 100) / 100];
  });
}"""
TEXTS = "#milestones .msh, #milestones .mtt, #milestones .newt, #milestones .bpill, #milestones .stale, #milestones .msc, " \
        "#milestones .mdate, #milestones .mst, #milestones .mupd, #milestones .wln, #milestones .lk, #milestones figcaption, #milestones .mslt, " \
        "#aa-tabs .aa-tab-new"


def test_rows_show_progress_from_the_board_target_status_and_new(tmp_path, ms_page):
    with browser_page(tmp_path, ms_page) as (page, _):
        _loaded(page)
        rows = _rows(page)
        assert page.locator("#milestones .msh").inner_text() == "Milestones"
        # At the top of Review, above the document.
        top = page.evaluate("() => [document.getElementById('milestones').getBoundingClientRect().bottom,"
                            " document.getElementById('content-frame').getBoundingClientRect().top]")
        assert top[0] <= top[1] + 0.5
        aot, sra, sri, uat, uw = (rows.nth(i) for i in range(5))
        # One segment a task up to 12; one bar above.
        assert [r.locator(".msb i").count() for r in (aot, sra)] == [1, 6]
        for r in (sri, uat):  # 17 and 140 tasks: one bar, a part a kind
            assert r.locator(".msb i").count() in (2, 3) and "sgs" not in r.locator(".msb").get_attribute("class")
        assert [r.locator(".msc").inner_text() for r in (aot, sra, sri, uat)] == ["1 task", "3/6", "10/17", "138/140"]
        assert sra.locator(".msb.sgs i.done").count() == 3 and sra.locator(".msb i.blocked").count() == 2
        assert "3 done, 2 blocked, 1 not started" in sra.locator(".msp").get_attribute("title")
        # A target only when real, amber when near.
        assert "soon" in aot.locator(".mdate").get_attribute("class") and uat.locator(".mdate svg").count() == 0
        assert [r.locator(".mst").inner_text() for r in (aot, sra, uat, uw)] == ["Waiting on Google", "Blocked", "At risk", "No one on it"]
        # The update shows only while New; silence shows.
        assert aot.locator(".newt").is_visible() and aot.locator(".mupd").is_visible()
        assert not sra.locator(".mupd").is_visible() and sra.locator(".stale").inner_text() == "No change in 4 weeks"
        assert sri.locator(".stale").count() == 0
        assert aot.locator(".bpill").get_attribute("href") == BOARD + "?bead=FLD-26f6j"
        # Opened: done when, next, burn-up, unfinished beads, N done, board, Stop. New is gone, on the server too.
        uat.locator(".mtt").click()
        assert uat.locator(".mx").is_visible() and uat.locator(".mtt").get_attribute("aria-expanded") == "true"
        assert "Done when:" in uat.locator(".mx").inner_text() and "Next:" in uat.locator(".mx").inner_text()
        assert uat.locator(".mschart svg path").count() == 3
        assert uat.locator(".msl .bpill").all_inner_texts() == ["FLD-0d1.139", "FLD-0d1.140"]
        assert uat.locator(".msl li.mut").inner_text() == "138 done ›"
        assert uat.locator("a.lk").first.inner_text() == "Open on the board ›"
        assert uat.locator(".newt").count() == 0
        _wait(lambda: not milestones.payload(ms_page, None)["rows"][3]["new"], page)
        aot.locator(".mtt").click()
        assert aot.locator(".mschart").count() == 0 and aot.locator(".wln .d").count() == 3  # earlier updates
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")


def test_review_tab_is_new_until_each_new_row_is_opened(tmp_path, ms_page):
    with browser_page(tmp_path, ms_page) as (page, _):
        _loaded(page)
        tab = page.locator('#aa-tabs a[data-view="review"]')
        mark = tab.locator(".aa-tab-new")
        _wait(lambda: mark.count() == 1, page)
        assert mark.inner_text() == "New" and mark.get_attribute("title") == "2 new updates in Milestones"
        assert tab.get_attribute("aria-label").endswith(", 2 new updates in Milestones")
        _rows(page).nth(0).locator(".mtt").click()
        _wait(lambda: mark.count() == 1 and mark.get_attribute("title") == "1 new update in Milestones", page)
        _rows(page).nth(3).locator(".mtt").click()
        _wait(lambda: mark.count() == 0, page)
    with browser_page(tmp_path, ms_page) as (page, _):  # seen on the server: no mark on the next visit
        _loaded(page)
        page.wait_for_timeout(300)
        assert page.locator("#aa-tabs .aa-tab-new").count() == 0


@pytest.mark.parametrize("width", [390, 768, 1024, 1440])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_no_sideways_scroll_and_enough_contrast(tmp_path, ms_page, width, theme):
    with browser_page(tmp_path, ms_page, width=width, height=900) as (page, _):
        page.evaluate("t => document.dispatchEvent(new CustomEvent('annotate:set-theme', { detail: t }))", theme)
        _loaded(page)
        _rows(page).nth(3).locator(".mtt").click()
        page.wait_for_timeout(100)
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
        wl = page.evaluate("() => { const w = document.getElementById('milestones'); return [w.scrollWidth, w.clientWidth]; }")
        assert wl[0] <= wl[1], wl
        low = [x for x in page.evaluate(CONTRAST, TEXTS) if x[1] < 4.5]
        assert low == [], (theme, low)


@pytest.mark.parametrize("width", [390, 1440])
def test_an_opened_milestone_below_the_box_shows_there_is_more(tmp_path, ms_page, width):
    # Mac hides scrollbars: a row cut by the box's bottom must fade, and stop fading once scrolled to the end.
    state = "() => { const w = document.getElementById('milestones'); return [w.classList.contains('more'), " \
            "getComputedStyle(w).maskImage, w.scrollHeight > w.clientHeight, w.getBoundingClientRect().height / innerHeight]; }"
    with browser_page(tmp_path, ms_page, width=width, height=900) as (page, _):
        _loaded(page)
        if width == 1440:  # the closed five leave most of the screen for the cards
            more, mask, over, share = page.evaluate(state)
            assert share <= 0.5 and more == over and (mask != "none") == over
        _rows(page).nth(3).locator(".mtt").click()
        page.wait_for_timeout(100)
        more, mask, over, _ = page.evaluate(state)
        assert over and more and mask != "none"
        page.evaluate("() => { const w = document.getElementById('milestones'); w.scrollTop = w.scrollHeight; }")
        _wait(lambda: page.evaluate(state)[:2] == [False, "none"], page)


def test_he_marks_a_card_and_a_sixth_asks_which_to_drop(tmp_path, ms_page):
    milestones.stop(ms_page, "FLD-7jl3z")  # four tracked: room for one mark
    with browser_page(tmp_path, ms_page) as (page, _):
        _wait(lambda: _rows(page).count() == 4, page, timeout_ms=15_000)
        feedback(page)

        def mark(cid):
            card = page.locator(f'#comment-list .citem[data-comment-id="{cid}"]')
            card.locator('[data-action="menu"]').click()
            card.locator('[data-action="milestone"]').click()
        mark("card-1")
        _wait(lambda: page.locator("#milestones .mr.mark").count() == 1, page)
        assert "#1 Put the Beads link in the header?" in page.locator("#milestones .mr.mark").inner_text()
        gf = lambda: page.evaluate("() => document.getElementById('gf-ta').value")  # noqa: E731
        assert gf() == "Track as a milestone: #1 Put the Beads link in the header?"
        assert page.locator("#send-count").inner_text() == "1"
        assert [m["n"] for m in json.loads((ms_page / "milestones.json").read_text())["marks"]] == [1]
        # A sixth asks which one to drop; picking one swaps them, both lines go with Send.
        mark("card-2")
        ask = page.locator("#milestones .msask")
        ask.wait_for()
        assert ask.locator("button").count() == 6  # five tracked and Keep them all
        ask.locator('[data-ms-drop="b:FLD-1aiv"]').click()
        _wait(lambda: page.locator("#milestones .mr.mark").count() == 2, page)
        assert gf().splitlines() == ["Track as a milestone: #1 Put the Beads link in the header?",
                                     "Stop tracking: Store release, iPhone (FLD-1aiv)",
                                     "Track as a milestone: #2 Archive the audit page?"]
        assert "FLD-1aiv" not in page.locator("#milestones .ms").inner_text()
        # Stop on a mark takes its line back.
        page.locator('#milestones [data-ms-unmark]').first.click()
        _wait(lambda: page.locator("#milestones .mr.mark").count() == 1, page)
        assert "#1 Put" not in gf()
        # Stop tracking from an opened row.
        row = _rows(page).first
        row.locator(".mtt").click()
        row.locator("[data-ms-stop]").click()
        _wait(lambda: "FLD-26f6j" not in page.locator("#milestones .ms").inner_text(), page)
        assert gf().splitlines()[-1] == "Stop tracking: Android open testing (FLD-26f6j)"


def test_done_shows_one_line_then_history(tmp_path, ms_page):
    milestones.track(ms_page, "FLD-26f6j", status="Done", update="Google approved build 104; open testing serves it.")
    with browser_page(tmp_path, ms_page) as (page, _):
        _wait(lambda: page.locator("#milestones .mdone").count() == 1, page, timeout_ms=15_000)
        assert _rows(page).count() == 4
        assert "Android open testing" in page.locator("#milestones .mdone").inner_text()
        history(page)
        _wait(lambda: "Android open testing" in page.locator("#hist-milestones").inner_text(), page)
        _wait(lambda: milestones.payload(ms_page, None)["history"], page)
    with browser_page(tmp_path, ms_page) as (page, _):  # the next visit: History only
        _wait(lambda: _rows(page).count() == 4, page, timeout_ms=15_000)
        assert page.locator("#milestones .mdone").count() == 0
