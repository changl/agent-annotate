"""#40118: "Put it back" never puts words into the answer of another question, over an open edit, or back
in a box when the server has them already."""

import json

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page
from test_send_small_fix import _agent, _box, _card, _drafts, _page, _publish, _reviewer, _store

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
ID = "question-1"
WORDS = "Yes, ship it as it is, both builds are fine."
IN_LIST = "Wait for the review first."
IN_DOCUMENT = "Other words, still being edited in the document, and longer than those in the list."
LOST = "[data-typed-lost]"


@pytest.fixture
def typed(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        page.set_viewport_size({"width": width, "height": 960})
        page.set_default_timeout(10000)
        feedback(page)
        page.directory, page.tmp, page.base = directory, tmp_path, page.url.split("#")[0]
        yield page


def _lose(page, box=None):
    """WORDS typed in the answer box of question 1 (or `box`); a fault then empties the box and its draft."""
    (box or _box(page, 1)).click()
    page.keyboard.type(WORDS, delay=2)
    page.evaluate("""() => { for (const d of [document, document.getElementById('content-frame').contentDocument])
        d.querySelectorAll('textarea').forEach(t => { t.value = ''; }); }""")
    page.evaluate("() => window.AnnotateDocs.reload()")
    playwright.expect(_card(page, 1).locator(LOST)).to_contain_text(WORDS)


@pytest.mark.parametrize("width", [1440], ids=["desk"])
def test_one_slow_redraw_does_not_hold_the_line_back(typed, width):
    """agent-annotate-gsec: the next draw waited ten times as long as the last one took: 7 s after one of 0.7 s."""
    page = typed
    _box(page, 1).click()
    page.evaluate("""() => { const all = document.getElementsByTagName.bind(document); let left = 1;
        document.getElementsByTagName = n => { if (n === 'textarea' && left && document.activeElement.value) { left = 0; const t = performance.now(); while (performance.now() - t < 700); window.__slowed = 1; } return all(n); }; }""")
    page.keyboard.type(WORDS, delay=12)
    page.wait_for_function("() => window.__slowed")
    page.evaluate("""() => { for (const d of [document, document.getElementById('content-frame').contentDocument])
        d.querySelectorAll('textarea').forEach(t => { t.value = ''; }); }""")
    page.evaluate("() => window.AnnotateDocs.reload()")
    playwright.expect(_card(page, 1).locator(LOST)).to_contain_text(WORDS, timeout=4000)


def _again(page):
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    page.wait_for_timeout(600)


def _harder(request):
    return dict(request, prompt="Delete the alpha part for good?")


@WIDTHS
@pytest.mark.parametrize("how", ["new-version", "in-place"])
def test_words_typed_on_another_question_never_become_an_answer(typed, width, how):
    page = typed
    _lose(page)
    if how == "new-version":
        _publish(page.tmp, page.directory, page.base, "v2", changed={1: _harder})
        new = next(c["id"] for c in _store(page.directory) if c["version"] == "v2" and c["number"] == 1)
    else:
        path = page.directory / "comments.json"  # the same card asks something else, as a carried one can
        store = json.loads(path.read_text())
        asked = next(c for cards in store["anchors"].values() for c in cards if c["id"] == ID)
        asked["decision_request"] = _harder(asked["decision_request"])
        path.write_text(json.dumps(store))
        new = ID
    _again(page)
    card = page.locator(f'#comment-list [data-comment-id="{new}"]')
    playwright.expect(card).to_contain_text("for good?")
    lost = card.locator(LOST)
    playwright.expect(lost).to_contain_text(WORDS)  # still there to read
    assert lost.get_by_role("button", name="Put it back").count() == 0
    page.locator("#typed-here > .gf-row").click()
    row = page.locator("#typed-here .typed-item").filter(has_text=WORDS)
    assert row.get_by_role("button", name="Copy").count() == 1 and row.get_by_role("button", name="Put it back").count() == 0
    # Once that question has an answer, they can go in the box for a new note.
    _reviewer(page.base, f"api/comments/{new}/decision", {"verdict": "comment", "text": "Not yet.", "defer_push": True})
    _again(page)
    lost.get_by_role("button", name="Put it back").click()
    playwright.expect(card.locator(f'[data-decision-say-ta="{new}"]')).to_have_value(WORDS)
    assert next(c for c in _store(page.directory) if c["id"] == new)["decision"]["text"] == "Not yet."


@WIDTHS
def test_a_reply_never_answers_another_question(typed, width):
    page = typed
    _agent(page.base, f"api/comments/{ID}", {"status": "addressed_by_agent", "response_text": "Both builds are up."}, method="PUT")
    _again(page)
    page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
    reply = page.locator(f'#comment-list [data-reply-for="{ID}"]')
    if not reply.count():
        _card(page, 1).locator(".citem-line-q").click()
        page.wait_for_timeout(500)
        feedback(page)  # on a phone the tap goes to the document
    _lose(page, reply)
    _publish(page.tmp, page.directory, page.base, "v2", changed={1: _harder})
    new = next(c["id"] for c in _store(page.directory) if c["version"] == "v2" and c["number"] == 1)
    _again(page)
    lost = page.locator(f'#comment-list [data-comment-id="{new}"]').locator(LOST)
    playwright.expect(lost).to_contain_text(WORDS)
    assert lost.get_by_role("button", name="Put it back").count() == 0
    assert page.evaluate("() => window.AnnotateDocs.sendables('review').total") == 0


@pytest.mark.parametrize("width", [1440], ids=["desk"])
def test_edits_open_in_the_list_and_the_document_both_keep_their_words(typed, width):
    page = typed
    _reviewer(page.base, f"api/comments/{ID}/decision", {"verdict": "comment", "text": "Ship it.", "defer_push": True})
    _again(page)
    card = _card(page, 1)
    if card.locator('[data-action="open-card"]').count():
        card.locator('[data-action="open-card"]').click()
    card.locator('[data-note-action="edit"][data-key="decision"]').click()
    card.locator("[data-note-edit]").click()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type(WORDS, delay=2)
    page.evaluate("() => document.querySelectorAll('[data-note-edit]').forEach(t => { t.value = ''; })")
    card.locator("[data-note-edit]").click()
    page.keyboard.type(IN_LIST, delay=2)
    item = page.frame_locator("#content-frame").locator(f'[data-strip-item="{ID}"]')
    if item.locator('[data-decision-action="unfold"]').count():
        item.locator('[data-decision-action="unfold"]').first.click()
    item.locator('[data-note-action="edit"][data-key="decision"]').click()
    item.locator("[data-note-edit]").click()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type(IN_DOCUMENT, delay=2)
    card.locator(LOST).filter(has_text=WORDS).get_by_role("button", name="Put it back").click()
    page.wait_for_timeout(1000)
    page.evaluate("() => window.AnnotateDocs.reload()")
    page.wait_for_timeout(1000)
    assert card.locator("[data-note-edit]").input_value() == WORDS + "\n\n" + IN_LIST
    assert IN_DOCUMENT in item.locator("[data-note-edit]").input_value()


@WIDTHS
def test_words_a_late_save_brought_are_not_put_back(typed, width):
    """The read that has them comes in after the button was drawn; the press lands before the next draw."""
    page = typed
    _lose(page)
    page.wait_for_timeout(4200)  # 3 s for the clocks, and the server cuts its time to whole seconds: only words written after that prove a save
    _reviewer(page.base, f"api/comments/{ID}/decision", {"verdict": "comment", "text": WORDS, "defer_push": True})
    drawn = page.evaluate("""([sel, id]) => new Promise(done => {
        const typed = window.AnnotateDocs.typed, was = typed.store();
        const button = document.querySelector(`#comment-list [data-comment-id="${id}"] ${sel} button`);
        const look = setInterval(() => { if (typed.store() === was) return;
            clearInterval(look); const there = button.isConnected; button.click(); done(there); }, 1);
        document.dispatchEvent(new Event('visibilitychange')); })""", [LOST, ID])
    assert drawn
    page.wait_for_timeout(1000)
    assert "say:" + ID not in _drafts(page)
    assert page.evaluate("() => [...document.querySelectorAll('[data-decision-say-ta]')].every(t => !t.value)")
    assert page.locator(LOST).count() == 0
    page.locator("#typed-here > .gf-row").click()
    playwright.expect(page.locator("#typed-here .typed-say").first).to_contain_text("Saved")
