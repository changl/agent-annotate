"""#40118: a text typed on 2.43.2 lies in the drafts without a record of its own (typed.js). Whatever the
page does to its box after the update, the words stay readable and can be put back."""

import json

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page
from test_send_small_fix import _agent, _page, _reviewer, _store, _stored

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
ID = "question-1"
S1 = "We can take the first part now."
LEFT = S1 + " And after the review we can ski p"
S2 = "Take the first part, then stop."
DRAFTS = "annotate:drafts:/:review"


def _say(base, text):
    _reviewer(base, f"api/comments/{ID}/decision", {"verdict": "comment", "text": text, "defer_push": True})


def _load(page, base, width, drafts):
    """The page as it opens after the update: old drafts, no record of any typed text."""
    page.set_viewport_size({"width": width, "height": 900})
    page.set_default_timeout(10000)
    page.goto("about:blank")
    page.goto(base, wait_until="networkidle")
    page.evaluate("""([key, drafts]) => { Object.keys(localStorage).filter(k => /^annotate:(typed|editing|drafts):/.test(k)).forEach(k => localStorage.removeItem(k));
        localStorage.setItem(key, JSON.stringify(drafts)); }""", [DRAFTS, drafts])
    _again(page)


def _again(page):
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    page.wait_for_timeout(600)


def _refresh(page):
    page.evaluate("() => window.AnnotateDocs.reload()")
    page.wait_for_timeout(1200)


def _open_card(page):
    page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
    card = page.locator(f'#comment-list [data-comment-id="{ID}"]')
    if card.locator('[data-action="open-card"]').count():
        card.locator('[data-action="open-card"]').click()
    return card


@WIDTHS
def test_an_old_editor_text_is_kept_when_its_answer_is_replaced(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        base = page.url.split("#")[0]
        _say(base, S1)
        _load(page, base, width, {f"note:{ID}|decision": LEFT})
        assert _open_card(page).locator("[data-note-edit]").input_value() == LEFT  # open again, as on 2.43.2
        assert page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('annotate:typed:')).length") == 0
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        _say(base, S2)  # another device replaces the answer
        for step in (_refresh, _again):
            step(page)
            card = _open_card(page)
            assert card.locator("[data-note-edit]").count() == 0
            playwright.expect(card).to_contain_text(S2)
            playwright.expect(card.locator("[data-typed-lost]")).to_contain_text(LEFT)
        card.locator("[data-typed-lost]").get_by_text("Put it back").click()
        assert _open_card(page).locator(f'[data-decision-say-ta="{ID}"]').input_value() == LEFT
        assert _stored(directory, 1)["decision"]["text"] == S2


@WIDTHS
def test_the_old_editor_stays_open_when_the_device_cannot_store_its_text(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, _, _, _):
        base = page.url.split("#")[0]
        _say(base, S1)
        _load(page, base, width, {f"note:{ID}|decision": LEFT})
        _open_card(page)
        page.evaluate("""() => { document.activeElement && document.activeElement.blur();
            const put = Storage.prototype.setItem;
            Storage.prototype.setItem = function (k, v) { if (k.startsWith('annotate:typed:')) throw new DOMException('full', 'QuotaExceededError'); return put.call(this, k, v); }; }""")
        _say(base, S2)
        for _ in range(2):
            _refresh(page)
            assert _open_card(page).locator("[data-note-edit]").input_value() == LEFT
            assert json.loads(page.evaluate("k => localStorage.getItem(k)", DRAFTS))[f"note:{ID}|decision"] == LEFT


def test_two_different_editor_texts_are_both_kept(tmp_path, monkeypatch):
    """The list's editor and the document's hold different words; the answer is then replaced."""
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, _, _, _):
        base = page.url.split("#")[0]
        _say(base, S1)
        _load(page, base, 1440, {f"note:{ID}|decision": LEFT})
        item = page.frame_locator("#content-frame").locator(f'[data-strip-item="{ID}"]')
        item.locator('[data-decision-action="unfold"]').click()
        item.locator('[data-note-action="edit"][data-key="decision"]').click()
        item.locator("[data-note-edit]").click()
        page.keyboard.press("End")
        page.keyboard.type(" Other words here.", delay=5)
        page.locator("#tab-feedback").click()
        _say(base, S2)
        _refresh(page)
        shown = _open_card(page).locator("[data-typed-lost]")
        playwright.expect(shown).to_have_count(2)
        assert LEFT in " ".join(shown.all_inner_texts()) and S1 + " Other words here." in " ".join(shown.all_inner_texts())


@WIDTHS
def test_putting_a_text_back_keeps_the_other_words_in_that_editor(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, _, _, _):
        base = page.url.split("#")[0]
        _say(base, S1)
        _load(page, base, width, {f"note:{ID}|decision": LEFT})
        page.evaluate("([id, text]) => window.AnnotateTyped.keep({ kind: 'note', card: id, part: 'decision', text })", [ID, "Something else entirely, long enough."])
        card = _open_card(page)
        card.locator("[data-typed-lost]").get_by_text("Put it back").click()
        page.wait_for_timeout(600)
        card = _open_card(page)
        assert card.locator(f'[data-decision-say-ta="{ID}"]').input_value() == "Something else entirely, long enough."
        playwright.expect(card.locator("[data-typed-lost]")).to_contain_text(LEFT)


@WIDTHS
def test_old_texts_in_the_other_boxes_stay_in_them(tmp_path, monkeypatch, width):
    """The add-note box, a reply and general feedback, while the answer is replaced and the cards are read again."""
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        base = page.url.split("#")[0]
        _say(base, S1)
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "The build is ready.", "version": "v1"}]})
        note = next(c["id"] for c in _store(directory) if c["text"] == "The build is ready.")
        texts = {f"say:{ID}": "An old note, not saved.", note: "An old reply, not sent.", "gf": "Old general feedback."}
        _load(page, base, width, texts)
        page.evaluate("() => document.activeElement && document.activeElement.blur()")
        _say(base, S2)
        for step in (_refresh, _again):
            step(page)
            card = _open_card(page)
            assert card.locator(f'[data-decision-say-ta="{ID}"]').input_value() == texts[f"say:{ID}"]
            assert page.locator(f'#comment-list [data-reply-for="{note}"]').first.input_value() == texts[note]
            assert page.locator("#gf-ta").input_value() == texts["gf"]
            assert json.loads(page.evaluate("k => localStorage.getItem(k)", DRAFTS)) == texts
        assert page.evaluate("() => window.AnnotateDocs.sendables('review').total") == 3
