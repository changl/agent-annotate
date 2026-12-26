"""#40118: the comment box of Library and of Findings, left with words, while these tabs are drawn again by themselves."""

import json

import pytest
from single_page import CHROME, browser_page, feedback, go
from test_box_with_words_stays import WATCH, _leave, _moves
from test_copy_editor import copy_site  # noqa: F401
from test_fix_ui_findings import findings, open_finding, refresh_in_background  # noqa: F401
from test_send_small_fix import Hold
from test_single_page_acceptance import workspace  # noqa: F401

from agent_annotate.copy_state import load_copy, save_copy

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])


def _type_and_leave(page, box):
    box.click()
    page.keyboard.type("My own words", delay=5)
    page.wait_for_timeout(500)
    _leave(page)
    box.evaluate(WATCH)
    assert _moves(page) == "ok"


def _comments(directory, anchor, category, n):
    """Older comments on the item: its part of the rail is longer than the screen."""
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"].setdefault(anchor, []).extend(
        {"id": f"note-{category}-{i}", "anchor_id": anchor, "category": category, "version": "v1", "author": "reviewer@example.com",
         "status": "open", "created_at": f"2026-10-02T10:{i:02}:00Z", "flagged_at": "2026-10-03T10:00:00Z", "text": f"Older comment {i}. " * 12}
        for i in range(n))
    path.write_text(json.dumps(store))


@WIDTHS
def test_new_copy_moves_nothing_in_the_library(tmp_path, copy_site, width):  # noqa: F811
    _comments(copy_site, "copy:hero", "library", 12)
    with browser_page(tmp_path, copy_site, width=width) as (page, _):
        go(page, "library", item="hero")
        feedback(page)
        if not page.locator("#sp-compose-ta").is_visible():
            page.locator("#sp-compose-toggle").click()
        page.evaluate("() => { document.getElementById('rail-library').scrollTop = 40; }")
        box = page.locator("#sp-compose-ta")
        _type_and_leave(page, box)
        copy = load_copy(copy_site)
        copy["blocks"][0]["revisions"].append({"id": "draft-3", "created_at": "2026-10-04T10:00:00Z", "author": {"id": "agent:copy"},
                                               "status": "draft", "delta": {"ops": [{"insert": "A newer headline\n"}]}})
        copy["blocks"][0]["current"] = "draft-3"
        save_copy(copy_site, copy)
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("() => document.querySelector('#sp-editor').innerText.includes('A newer headline')")
        page.wait_for_timeout(500)
        assert _moves(page) == "ok"
        assert box.input_value() == "My own words"


@WIDTHS
def test_a_proof_that_failed_to_load_comes_with_the_next_read(tmp_path, findings, width):  # noqa: F811
    """Review 23: the failed picture was kept as if it had loaded. When it comes, the box below it stays."""
    _comments(findings, "finding:contrast", "findings", 12)
    with browser_page(tmp_path, findings, width=width) as (page, _):
        page.add_style_tag(content="* { overflow-anchor: none !important }")  # as in Safari: Chrome would hide a move
        works, asked = [False], []

        def proof(route):
            asked.append(route.request.url)
            picture = '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="240"><rect width="300" height="240"/></svg>'
            route.fulfill(status=200, content_type="image/svg+xml", body=picture) if works[0] else route.fulfill(status=503)
        page.route("**/attachments/proof.svg", proof)
        go(page, "findings")
        open_finding(page, "finding-21")
        feedback(page)
        wide = "() => document.querySelector('#rail-findings .fix-proof-img img').naturalWidth"
        page.wait_for_function("() => document.querySelector('#rail-findings .fix-proof-img img').complete")
        page.locator("#f-reopen").click()
        box = page.locator("#f-reopen-ta")
        page.evaluate("() => { document.getElementById('rail-findings').scrollTop += 60; }")  # room to scroll both ways
        _type_and_leave(page, box)
        for _ in range(2):  # it fails again and again
            refresh_in_background(page)
            page.wait_for_timeout(300)
        assert page.evaluate(wide) == 0 and _moves(page) == "ok"
        works[0] = True
        refresh_in_background(page)
        page.wait_for_function(f"() => ({wide})() === 300")
        page.wait_for_timeout(300)
        assert _moves(page) == "ok" and box.input_value() == "My own words"
        loads = len(asked)
        refresh_in_background(page)
        page.wait_for_timeout(300)
        assert len(asked) == loads and page.evaluate(wide) == 300  # it is there now and stays


@WIDTHS
def test_a_slow_list_that_changes_moves_nothing_in_findings(tmp_path, findings, width):  # noqa: F811
    """Another computer sends a comment of his that is still unsent here. The list that says so is slow, and lands under his words."""
    _comments(findings, "finding:contrast", "findings", 12)
    with browser_page(tmp_path, findings, width=width) as (page, base):
        go(page, "findings")
        open_finding(page, "finding-21")
        feedback(page)
        unsent = int(page.locator("#send-count").text_content())
        assert page.request.post(base + "api/push-session", data={}).ok
        slow = Hold(page, "**/comments.json?view=page*", answered=True)
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        slow.wait()
        page.locator("#f-reopen").click()
        box = page.locator("#f-reopen-ta")
        box.scroll_into_view_if_needed()
        _type_and_leave(page, box)
        page.evaluate("() => { document.getElementById('f-reopen-ta').dataset.old = '1'; }")
        slow.release()
        page.wait_for_function("n => +document.getElementById('send-count').textContent < n", arg=unsent)
        page.wait_for_timeout(700)
        assert not box.get_attribute("data-old")  # it was drawn again
        assert page.evaluate("() => document.querySelector('#rail-findings .fix-proof-img img').naturalWidth") > 0  # and its proof shows
        assert _moves(page) == "ok"
        assert box.input_value() == "My own words"
