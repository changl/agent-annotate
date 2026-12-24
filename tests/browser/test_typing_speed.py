"""vi0u: with a very long list loaded, a key in the open Send window counted every card a dozen times, and Earlier
feedback was drawn in the background meanwhile. The tests count the work, not the time."""

import pytest
from test_keep_drafts import _directory, _poll, _session
from test_page_budget import _long_history

playwright = pytest.importorskip("playwright.sync_api")

CARD = "question-11"
# How often the page goes through all its cards from now on (each time it reads the store's anchors).
PASSES = """() => { const store = AnnotateDocs.store(), anchors = store.anchors; window.__passes = 0;
  Object.defineProperty(store, 'anchors', { configurable: true, enumerable: true, get() { window.__passes++; return anchors; } }); }"""
LEFT = "() => document.querySelectorAll('#sec-body-earlier > .earlier-block[data-block]').length"


def _whole_list(page):
    page.locator('#comment-list [data-section-toggle="earlier"]').click()
    page.wait_for_function("() => !AnnotateDocs.store().partial")
    page.wait_for_function(f"() => document.querySelector('#sec-body-earlier .citem') && ({LEFT})() === 0")


def _row(page):
    """The Send window, with the box of this question's row open and its answer typed."""
    page.locator(f'#comment-list [data-decision-say-ta="{CARD}"]').fill("My own")
    page.locator("#send-btn").click()
    page.locator(f'#sum-list [data-sum-edit="{CARD}"]').click()
    box = page.locator(f'#sum-list [data-decision-say-ta="{CARD}"]')
    box.click()
    page.keyboard.press("ControlOrMeta+End")
    page.wait_for_timeout(700)
    return box


@pytest.mark.parametrize("where", ["row", "general"])
def test_a_key_in_the_send_window_counts_the_cards_once(tmp_path, where):
    directory = _directory(tmp_path)
    _long_history(directory, 100)
    with _session(tmp_path, directory) as (page, _base, _):
        _whole_list(page)
        box = _row(page)
        if where == "general":
            box = page.locator("#sum-gf-ta")
            box.click()
        page.wait_for_timeout(700)
        page.evaluate(PASSES)
        page.keyboard.press("x")
        page.wait_for_timeout(100)  # its frame; the look at kept texts comes later
        passes = page.evaluate("() => window.__passes")
        assert 0 < passes <= 16, passes  # 24 in the row and 46 in general feedback before
        assert box.input_value().endswith("x")
        playwright.expect(page.locator("#sum-send-n")).to_have_text("2" if where == "general" else "1")
        playwright.expect(page.locator("#send-count")).to_have_text("2" if where == "general" else "1")


def test_a_row_takes_its_place_when_a_key_leaves_it(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _base, _):
        box = _row(page)
        box.fill("")
        page.wait_for_timeout(300)
        assert page.locator("#sum-send-n").text_content() == "0" and box.is_visible()  # still being changed: it stays
        page.keyboard.press("Tab")
        playwright.expect(page.locator("#round-confirm-sub")).to_have_text("Nothing to send yet.")


def test_earlier_feedback_is_not_drawn_while_he_types(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 1500)  # 60 blocks
    with _session(tmp_path, directory) as (page, _base, _):
        box = page.locator(f'#comment-list [data-decision-say-ta="{CARD}"]')
        box.click()
        page.evaluate("""() => { window.__drawn = 0; // blocks drawn within half a second of a key
          let key = -1e9; document.addEventListener('input', () => { key = performance.now(); }, true);
          new MutationObserver(list => { if (performance.now() - key < 450) window.__drawn += list.filter(m => m.target.classList?.contains('earlier-block')
            && [...m.addedNodes].some(n => n.classList?.contains('citem'))).length; }).observe(document.getElementById('comment-list'), { childList: true, subtree: true }); }""")
        page.evaluate("() => AnnotateDocs.comments().length")
        page.keyboard.type("a")
        page.evaluate("() => document.querySelector('[data-section-toggle=\"earlier\"]').click()")
        for _ in range(12):
            page.keyboard.type("b", delay=100)
        page.wait_for_function("() => !AnnotateDocs.store().partial")
        for _ in range(12):
            page.keyboard.type("c", delay=100)
        left = page.evaluate(LEFT)
        drawn = page.evaluate("() => window.__drawn")
        assert left > 40 and drawn <= 6, (left, drawn)  # only what is near the screen is drawn at once
        page.wait_for_function(f"() => ({LEFT})() === 0")  # and the rest once the keys rest
        assert box.input_value() == "a" + "b" * 12 + "c" * 12


def test_an_answer_saved_elsewhere_redraws_its_card_only(tmp_path):
    """With the Send window open: the row and the number come, and the long list is not drawn again."""
    directory = _directory(tmp_path)
    _long_history(directory, 100)
    with _session(tmp_path, directory) as (page, base, _):
        _whole_list(page)
        box = _row(page)
        other = "reply-card"
        page.evaluate("() => { window.__old = document.querySelector('#sec-body-earlier .citem'); }")
        assert page.request.post(f"{base}api/comments/{other}/reply", data={"text": "Said elsewhere"}).ok
        _poll(page, 2)
        playwright.expect(page.locator("#sum-send-n")).to_have_text("2")
        playwright.expect(page.locator(f'#sum-list [data-sum-id="{other}"]')).to_contain_text("Said elsewhere")
        playwright.expect(page.locator(f'#comment-list [data-section="ready"] [data-comment-id="{other}"]')).to_contain_text("Said elsewhere")
        assert page.evaluate("() => window.__old.isConnected")
        assert box.input_value() == "My own"
