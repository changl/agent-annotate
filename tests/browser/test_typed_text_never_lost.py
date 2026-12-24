"""#40118: whatever the page does to a box, every word typed stays visible or listed, and "Put it back" restores it.

Typed with real keys. `EMPTY` stands for any fault that clears the boxes: the cause does not matter here.
"""

import json

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import (
    Hold,
    _agent,
    _box,
    _card,
    _open_send,
    _page,
    _poll,
    _press_send,
    _publish,
    _store,
)

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
FIRST = "Keep the blue door and move the lamp to the left side, please."
MORE = " Then we can paint the fe"
SECOND = "My words went away, so here they are again: blue door, lamp left."
EMPTY = """() => { for (const d of [document, document.getElementById('content-frame').contentDocument])
    d.querySelectorAll('textarea').forEach(t => { t.value = ''; }); }"""
LOST = "[data-typed-lost]"


@pytest.fixture
def typed(tmp_path, monkeypatch, request):
    width = request.node.callspec.params.get("width", 1440) if hasattr(request.node, "callspec") else 1440
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_viewport_size({"width": width, "height": 960})
        page.set_default_timeout(10000)
        feedback(page)
        page.sends, page.directory, page.tmp, page.width = sends, directory, tmp_path, width
        yield page


def _type(page, box, text):
    box.click()
    page.keyboard.press("End")
    page.keyboard.type(text, delay=2)


def _all_words(page):
    """Everything the reviewer can read or find: the cards, the list, and the boxes, in the page and the document."""
    row = page.locator("#typed-here > .gf-row")
    if row.count() and row.get_attribute("aria-expanded") == "false":
        page.locator("#drawer").evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")  # the phone's panel slides in
        row.click(force=True)
        page.wait_for_timeout(100)
    return page.evaluate("""() => [document, document.getElementById('content-frame').contentDocument].map(d =>
        d.body.innerText + ' ' + [...d.querySelectorAll('textarea')].map(t => t.value).join(' ')).join(' ')""")


def _states(page):
    _all_words(page)
    return page.locator("#typed-here .typed-say").all_inner_texts()


def _lost(page, n=1):
    return _card(page, n).locator(LOST)


def _put_back(page, box, text, n=1):
    _lost(page, n).filter(has_text=text).get_by_role("button", name="Put it back").click()
    playwright.expect(box).to_have_value(text)
    playwright.expect(_lost(page, n)).to_have_count(0)


@WIDTHS
def test_an_emptied_box_shows_its_words_on_the_card_through_everything(typed, width):
    page = typed
    _type(page, _box(page, 1), FIRST)
    page.wait_for_timeout(1500)
    assert page.locator(LOST).count() == 0  # it is in its box
    page.evaluate(EMPTY)
    playwright.expect(_lost(page)).to_contain_text(FIRST)
    assert "You typed this at" in _lost(page).inner_text() and "Not saved." in _lost(page).inner_text()
    playwright.expect(page.locator("#typed-here .typed-n")).to_have_text("1 not saved")
    page.evaluate("() => window.AnnotateDocs.reload()")  # the list is drawn again
    playwright.expect(_lost(page)).to_contain_text(FIRST)
    _publish(page.tmp, page.directory, page.url.split("#")[0], "v2")
    _poll(page)
    playwright.expect(page.locator("#comment-list").locator(LOST)).to_contain_text(FIRST)
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    new = next(c["id"] for c in _store(page.directory) if c["version"] == "v2" and c["number"] == 1)
    shown = page.locator(f'#comment-list [data-comment-id="{new}"]').locator(LOST)  # the question's new copy
    playwright.expect(shown).to_contain_text(FIRST)
    shown.get_by_role("button", name="Put it back").click()
    playwright.expect(page.locator(f'#comment-list [data-decision-say-ta="{new}"]')).to_have_value(FIRST)
    playwright.expect(page.locator(LOST)).to_have_count(0)


@WIDTHS
def test_the_evening_of_the_fault(typed, width):
    """An answer is saved, typing goes on, the box is emptied, a new text is typed and saved, the old one comes back."""
    page = typed
    _type(page, _box(page, 1), FIRST)
    _card(page, 1).locator('[data-note-action="add"]').click()
    playwright.expect(_card(page, 1)).to_contain_text(FIRST)
    page.wait_for_timeout(600)
    _type(page, _box(page, 1), FIRST + MORE)
    page.evaluate(EMPTY)
    playwright.expect(_lost(page)).to_contain_text(FIRST + MORE)
    _type(page, _box(page, 1), SECOND)
    page.wait_for_timeout(400)
    playwright.expect(_lost(page)).to_have_count(1)  # the earlier text still stands there
    _card(page, 1).locator('[data-note-action="add"]').click()
    playwright.expect(_box(page, 1)).to_have_value("")
    page.wait_for_timeout(1500)
    assert FIRST + MORE in _all_words(page) and SECOND in _all_words(page)
    _put_back(page, _box(page, 1), FIRST + MORE)
    states = _states(page)
    assert len(states) == 3 and sum("Saved" in s for s in states) == 2, states
    assert sum("still in its box" in s for s in states) == 1, states


@WIDTHS
def test_typing_goes_on_while_a_save_takes_twelve_seconds(typed, width):
    page = typed
    page.set_default_timeout(25000)
    hold = Hold(page, "**/api/comments/question-1/decision*")
    _type(page, _box(page, 1), FIRST)
    _card(page, 1).locator('[data-note-action="add"]').click()
    hold.wait()
    page.wait_for_timeout(300)
    assert not any("Not saved" in s and "box" not in s for s in _states(page))
    _type(page, _box(page, 1), MORE)
    page.wait_for_timeout(11500)
    playwright.expect(page.locator(LOST)).to_have_count(0)
    page.evaluate(EMPTY)
    assert FIRST in _all_words(page) and MORE.strip() in _all_words(page)
    hold.release()
    page.wait_for_timeout(1500)
    assert MORE.strip() in _lost(page).inner_text() and FIRST in _all_words(page)
    whole = _lost(page).locator(".typed-words").text_content()
    _put_back(page, _box(page, 1), whole)


@WIDTHS
def test_a_reply_on_its_way_says_saving_and_a_failed_one_is_kept(typed, width):
    page = typed
    hold = Hold(page, "**/api/comments/question-1/reply*")
    _type(page, _box(page, 1), FIRST)
    _card(page, 1).locator('[data-note-action="add"]').click()
    page.wait_for_timeout(1000)
    _type(page, _box(page, 1), SECOND)
    _card(page, 1).locator('[data-note-action="add"]').click()
    hold.wait()
    page.wait_for_timeout(500)
    playwright.expect(page.locator(LOST)).to_have_count(0)
    for route, _ in hold.held:
        route.abort("failed")
    hold.held, hold.open = [], False
    page.wait_for_timeout(1000)
    assert SECOND in _all_words(page)
    page.evaluate(EMPTY)
    _put_back(page, _box(page, 1), SECOND)
    _card(page, 1).locator('[data-note-action="add"]').click()
    page.wait_for_timeout(1500)
    assert all("Saved" in s for s in _states(page)), _states(page)
    assert _press_send(page, width) is None
    wait_sends(page.sends, 1)
    feedback(page)
    page.wait_for_timeout(1500)
    assert len(_states(page)) == 2 and all("Sent" in s for s in _states(page)), _states(page)


@WIDTHS
def test_two_tabs_never_lose_each_others_words(typed, width):
    page = typed
    with page.expect_popup() as popup:
        page.evaluate("() => { window.open(location.href); }")
    other = popup.value
    other.set_viewport_size({"width": width, "height": 960})
    other.wait_for_load_state("networkidle")
    ready(other)
    feedback(other)
    _type(page, _box(page, 1), FIRST)
    _type(other, _box(other, 1), SECOND)
    _type(page, _box(page, 2), MORE.strip())
    for tab in (page, other):
        tab.evaluate(EMPTY)
        tab.evaluate("() => window.AnnotateDocs.reload()")
    for tab in (page, other):
        tab.wait_for_timeout(1500)
        assert all(text in _all_words(tab) for text in (FIRST, SECOND, MORE.strip()))
        playwright.expect(_lost(tab)).to_have_count(2)
    other.close()
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    assert all(text in _all_words(page) for text in (FIRST, SECOND, MORE.strip()))
    _lost(page).filter(has_text=SECOND).get_by_role("button", name="Put it back").click()
    playwright.expect(_box(page, 1)).to_have_value(SECOND)
    _lost(page).filter(has_text=FIRST).get_by_role("button", name="Put it back").click()
    playwright.expect(_box(page, 1)).to_have_value(FIRST + "\n\n" + SECOND)  # nothing in the box is overwritten


def test_a_save_never_marks_newer_words_when_another_tab_replaced_the_record(typed):
    """Review 12: the first save's answer comes after another tab touched the record and typing went on."""
    page = typed
    _type(page, _box(page, 1), FIRST)
    page.evaluate("""text => {
        const card = document.querySelector('#comment-list [data-decision-say-ta]').dataset.decisionSayTa;
        window.saved = window.AnnotateTyped.going({ card, text });
        const [key, newValue] = Object.entries(localStorage).find(([, v]) => { try { return JSON.parse(v).text === text; } catch { return false; } });
        window.record = key;
        window.dispatchEvent(new StorageEvent('storage', { key, newValue }));
    }""", FIRST)
    page.keyboard.type(MORE)
    page.evaluate("() => window.saved()")
    kept = json.loads(page.evaluate("() => localStorage.getItem(window.record)"))
    assert kept["text"] == FIRST + MORE and not kept.get("saved")
    # The other tab's newer words are on the device, and its storage event is not here yet: at the press, and at the answer.
    now = page.evaluate("""([text, newer]) => {
        const card = document.querySelector('#comment-list [data-decision-say-ta]').dataset.decisionSayTa;
        const put = words => localStorage.setItem(window.record, JSON.stringify({ ...JSON.parse(localStorage.getItem(window.record)), text: words }));
        const read = () => { const r = JSON.parse(localStorage.getItem(window.record)); return [r.text, !!r.saved]; };
        put(newer);
        const early = window.AnnotateTyped.going({ card, text });
        const press = read();
        early();
        const first = read();
        put(text);
        const late = window.AnnotateTyped.going({ card, text });
        put(newer);
        late();
        return [press, first, read()];
    }""", [FIRST + MORE, FIRST + MORE + SECOND])
    assert now == [[FIRST + MORE + SECOND, False]] * 3


@WIDTHS
def test_every_kind_of_box_is_covered(typed, width):
    page, frame = typed, typed.frame_locator("#content-frame")
    base = page.url.split("#")[0]
    # General feedback, and a note edit in the list.
    page.locator("#general-feedback-toggle").click()
    _type(page, page.locator("#gf-ta"), "General " + FIRST)
    _type(page, _box(page, 2), "Answer two.")
    _card(page, 2).locator('[data-note-action="add"]').click()
    page.wait_for_timeout(1000)
    _box(page, 2)
    _card(page, 2).locator('[data-note-action="edit"]').first.click()
    _type(page, _card(page, 2).locator("[data-note-edit]"), " Edited " + FIRST)
    # A question box in the document, and a comment on a paragraph.
    if width == 390:
        page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
    _type(page, frame.locator('textarea[data-strip-say="question-3"]'), "Document " + FIRST)
    page.evaluate(EMPTY)
    playwright.expect(frame.locator('[data-strip-item="question-3"]').locator(LOST)).to_contain_text("Document " + FIRST)
    frame.get_by_text("Build passed on both machines.").first.click()
    page.locator("#popover.vis").wait_for()
    _type(page, page.locator("#pop-ta"), "Comment " + FIRST)
    page.evaluate("() => { document.getElementById('pop-ta').value = ''; }")
    # A reply under a comment of the reviewer's own.
    page.evaluate("() => document.getElementById('pop-close').click()")
    _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks:p1", "text": "A note from the agent.", "version": "v1"}]})
    page.wait_for_timeout(300)
    _poll(page)
    page.evaluate("() => window.AnnotateDocs.reload()")
    feedback(page)
    page.wait_for_timeout(1000)
    _type(page, page.locator("#comment-list .reply-ta").first, "Reply " + FIRST)
    page.evaluate(EMPTY)
    # The boxes in the Send window.
    page.locator("#typed-here .typed-n").wait_for()
    _open_send(page, width)
    _type(page, page.locator("#sum-gf-ta"), "Window " + FIRST)
    page.evaluate(EMPTY)
    page.keyboard.press("Escape")
    feedback(page)
    page.wait_for_timeout(1500)
    words = _all_words(page)
    kinds = ["General ", "Edited ", "Document ", "Comment ", "Reply ", "Window "]
    assert all(kind + FIRST in words for kind in kinds)
    for label, box in (("General feedback", "#gf-ta"), ("Comment", "#pop-ta")):
        text = label.split()[0] + " " + FIRST
        item = page.locator("#typed-here .typed-item").filter(has_text=text).first
        whole = item.locator(".typed-words").text_content()  # general feedback went on in the Send window
        item.get_by_role("button", name="Put it back").click()
        playwright.expect(page.locator(box)).to_have_value(whole)


@pytest.mark.parametrize("how", ["redraw", "late-save", "newer-answer"])
@pytest.mark.parametrize("where", ["list", "document"])
def test_the_note_editor_never_takes_words_with_it(typed, where, how):
    """The fault of that evening: the pencil's editor closes in the middle of a word."""
    page = typed
    page.set_default_timeout(25000)
    frame = page.frame_locator("#content-frame")
    strip = frame.locator('[data-strip-item="question-1"]')
    hold = Hold(page, "**/api/comments/question-1/decision*", answered=True) if how == "late-save" else None
    _type(page, _box(page, 1), FIRST)
    _card(page, 1).locator('[data-note-action="add"]').click()
    page.wait_for_timeout(800)
    if where == "list":
        _box(page, 1)
        root = _card(page, 1)
    else:
        if strip.locator('[data-note-action="edit"]').count() == 0:
            strip.locator('[data-decision-action="unfold"]').first.click()
        root = strip
    root.locator('[data-note-action="edit"]').first.click()
    editor = root.locator('[data-note-edit="question-1"]')
    editor.click()
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(MORE, delay=2)
    if how == "late-save":
        page.wait_for_timeout(16500)  # the page gives up on the save, although the server took it
        hold.release()
    elif how == "newer-answer":
        page.evaluate("""text => fetch('./api/comments/question-1/decision' + location.search, { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ verdict: 'comment', text }) }).then(r => { if (!r.ok) throw new Error(r.status); })""", SECOND)
        _poll(page)
        page.evaluate("() => window.AnnotateDocs.reload()")
    page.evaluate("""() => { document.querySelectorAll('[data-note-edit]').forEach(t => t.remove());
        document.getElementById('content-frame').contentDocument.querySelectorAll('[data-note-edit]').forEach(t => t.remove()); }""")
    page.wait_for_timeout(1500)
    assert FIRST + MORE in _all_words(page)
    button = page.locator(f"{LOST}, #typed-here .typed-item").filter(has_text=FIRST + MORE).get_by_role("button", name="Put it back").first
    if button.count():
        button.click()
    page.wait_for_function("""text => [document, document.getElementById('content-frame').contentDocument].some(d =>
        [...d.querySelectorAll('textarea')].some(t => t.value.includes(text)))""", arg=FIRST + MORE)
    if how == "newer-answer":
        assert next(c for c in _store(page.directory) if c["id"] == "question-1")["decision"]["text"] == SECOND


def test_the_page_can_hand_over_a_text_it_takes_out_of_a_box(typed):
    page = typed
    page.evaluate("text => window.AnnotateTyped.keep({ kind: 'note', card: 'question-1', part: 'decision', text })", FIRST)
    playwright.expect(_lost(page)).to_contain_text(FIRST)
    _put_back(page, _box(page, 1), FIRST)


def test_ordinary_work_never_says_not_saved(typed):
    """A choice with a note, two answers joined, a box that mirrors another, a rewrite, a new version, a Send."""
    page = typed
    wrong = []

    def look():
        page.wait_for_timeout(1300)
        wrong.extend(page.locator(LOST).all_inner_texts())
        wrong.extend(page.frame_locator("#content-frame").locator(LOST).all_inner_texts())
        wrong.extend(t for t in page.locator("#typed-here .typed-n").all_inner_texts() if "not saved" in t)

    _type(page, _box(page, 1), FIRST)
    look()
    _card(page, 1).locator('[data-decision-action="custom"][data-option-id="now"]').click()
    look()
    _type(page, _box(page, 1), SECOND)
    _card(page, 1).locator('[data-decision-action="change"]').click()
    look()
    _card(page, 1).locator('[data-decision-action="custom"][data-option-id="later"]').click()  # the note and the box, joined
    look()
    _type(page, _box(page, 3), "First try of a sentence that I do not like.")
    for _ in range(30):
        page.keyboard.press("Backspace")
    page.keyboard.type("much better", delay=2)
    look()
    _type(page, page.frame_locator("#content-frame").locator('textarea[data-strip-say="question-4"]'), FIRST)
    look()
    _publish(page.tmp, page.directory, page.url.split("#")[0], "v2")
    _poll(page)
    look()
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    look()
    assert _press_send(page, 1440) is None
    wait_sends(page.sends, 1)
    look()
    assert not wrong, wrong
    states = _states(page)
    assert sum("Sent" in s for s in states) >= 4 and sum("removed by you" in s for s in states) == 1, states


# Reads and saves as slow as the page is told; the whole list always takes 12 s. The page's own limits still apply.
SLOW = """(() => { const real = window.fetch;
  window.fetch = async (url, options = {}) => {
    const u = String(url && url.url || url), at = window.top.__slow || {};
    const ms = /comments\\.json.*view=poll/.test(u) ? 12000 : /comments\\.json/.test(u) ? at.read || 0 : options.method === 'POST' ? at.save || 0 : 0;
    if (ms) await new Promise((go, stop) => { const t = setTimeout(go, ms), s = options.signal;
      if (s) s.addEventListener('abort', () => { clearTimeout(t); stop(s.reason); }); });
    return real(url, options);
  }; })();"""
# Every "Not saved" the page ever draws, however short, on a card or in the row above the list.
WATCH = """() => { window.__said = [];
  for (const d of [document, document.getElementById('content-frame').contentDocument]) new d.defaultView.MutationObserver(() => {
    for (const n of d.querySelectorAll('[data-typed-lost], .typed-n')) if (/not saved/i.test(n.textContent)) {
      const row = (d === document ? 'list: ' : 'document: ') + n.textContent; if (!__said.includes(row)) __said.push(row); }
  }).observe(d, { childList: true, subtree: true, characterData: true }); }"""


@pytest.mark.parametrize("read", [0, 2500], ids=["quick-read", "slow-read"])
@pytest.mark.parametrize("save", [0, 1500], ids=["quick-save", "slow-save"])
@pytest.mark.parametrize("where", ["list", "document"])
def test_an_ordinary_save_never_says_not_saved_for_a_moment(typed, where, save, read):
    """From the first key until after the last redraw: an answer in words, a choice with words, and a second note."""
    page = typed
    page.context.add_init_script(SLOW)
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    page.evaluate(WATCH)
    page.evaluate("slow => { window.__slow = slow; }", {"save": save, "read": read})
    frame = page.frame_locator("#content-frame")

    def card(n):
        return _card(page, n) if where == "list" else frame.locator(f'[data-strip-item="question-{n}"]')

    def words(n, text):
        _type(page, card(n).locator(f'[data-decision-say-ta="question-{n}"]').first, text)

    words(1, "In words, saved at once.")
    if where == "list":
        card(1).locator('[data-note-action="add"]').click()
    else:
        card(1).locator('[data-decision-action="comment"]').click()
    words(2, "A choice with these words.")
    card(2).locator('[data-decision-action="custom"][data-option-id="now"]').click()
    page.wait_for_timeout(save + read + 1500)
    if where == "document" and not card(2).locator("textarea").count():
        card(2).locator('[data-decision-action="unfold"]').first.click()
    elif where == "list":
        _box(page, 2)
    words(2, "And a second note.")
    card(2).locator('[data-note-action="add"]').click()
    page.wait_for_timeout(save + read + 2500)
    assert page.evaluate("() => __said") == []
    states = _states(page)
    assert len(states) == 3 and all("Saved" in s for s in states), states


def test_words_the_reviewer_deletes_are_listed_not_shown_on_the_card(typed):
    page = typed
    _type(page, _box(page, 1), FIRST)
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.press("Backspace")
    page.wait_for_timeout(1500)
    assert page.locator(LOST).count() == 0
    assert FIRST in _all_words(page) and "removed by you" in _states(page)[0]
    page.locator("#typed-here .typed-item").get_by_role("button", name="Put it back").click()
    playwright.expect(_box(page, 1)).to_have_value(FIRST)


def test_a_short_answer_is_not_taken_for_part_of_a_longer_one(typed):
    page = typed
    _type(page, _box(page, 1), "no")
    page.evaluate(EMPTY)
    _type(page, _box(page, 1), "not now")
    playwright.expect(_lost(page).locator(".typed-words")).to_have_text("no")


def test_cancel_after_a_reload_is_the_reviewers_own(typed):
    page = typed
    page.locator("#general-feedback-toggle").click()
    _type(page, page.locator("#gf-ta"), FIRST)
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    page.locator("#general-feedback-toggle").click()
    playwright.expect(page.locator("#gf-ta")).to_have_value(FIRST)
    page.locator("#gf-cancel").click()
    page.wait_for_timeout(1300)
    assert FIRST in _all_words(page) and "removed by you" in _states(page)[0]


def test_a_card_that_is_not_loaded_has_its_words_in_the_list(typed):
    page = typed
    _type(page, _box(page, 1), FIRST)
    # The record as an earlier version of the page left it: its card is not in the short list.
    page.evaluate("""() => { const k = Object.keys(localStorage).find(k => k.startsWith('annotate:typed:'));
        const r = Object.assign(JSON.parse(localStorage.getItem(k)), { id: 'x', card: 'elsewhere', n: 105 });
        localStorage.setItem(k.replace(/[^:]*$/, 'x'), JSON.stringify(r)); localStorage.removeItem(k); }""")
    page.route("**/comments.json?view=poll*", lambda route: route.abort())
    page.evaluate("() => localStorage.setItem('annotate:drafts:/:review', JSON.stringify({ 'say:elsewhere': 'Another' }))")
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    page.wait_for_timeout(1000)
    assert FIRST in _all_words(page)
    assert "#105" in _states(page)[0] and "Not saved" in _states(page)[0]


@WIDTHS
def test_a_full_device_is_said_on_the_page_and_the_words_stay(typed, width):
    page = typed
    page.evaluate("""() => { let size = 1 << 20; let i = 0;
        while (size >= 1) { try { localStorage.setItem('fill:' + i, 'x'.repeat(size)); i++; } catch { size = size >> 1; } } }""")
    _type(page, _box(page, 1), FIRST)
    alert = page.locator("#typed-here [role=alert], #typed-here .decision-feedback.is-error")
    playwright.expect(alert.first).to_contain_text("storage is full or blocked")
    page.evaluate(EMPTY)
    playwright.expect(_lost(page)).to_contain_text(FIRST)
    page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('fill:')).forEach(k => localStorage.removeItem(k))")
    _type(page, _box(page, 2), SECOND)
    playwright.expect(alert).to_have_count(0)
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    assert FIRST in _all_words(page) and SECOND in _all_words(page)


# Leaves the device `n` characters of room.
FILL = """n => { let size = 1 << 20, i = 0;
    while (size >= 1) { try { localStorage.setItem('fill:' + i, 'x'.repeat(size)); i++; } catch { size = size >> 1; } }
    localStorage.setItem('fill:0', localStorage.getItem('fill:0').slice(n)); }"""
LONG = " ".join(f"word{i}" for i in range(80)) + " end."


def _reload(page):
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)


@pytest.mark.parametrize("how", ["typed", "pasted"])
def test_words_the_device_has_room_for_once_are_there_after_a_reload(typed, how):
    page = typed
    box = _box(page, 1)
    box.click()
    once = len("annotate:drafts:/:review") + len(json.dumps({"say:" + box.get_attribute("data-decision-say-ta"): LONG}))
    page.evaluate(FILL, once + 20)
    if how == "typed":
        page.keyboard.type(LONG)
    else:
        page.keyboard.insert_text(LONG)
    _reload(page)
    playwright.expect(_box(page, 1)).to_have_value(LONG)


def test_sent_and_saved_records_make_room_for_a_draft_and_unsaved_ones_stay(typed):
    page = typed
    page.evaluate("""() => { const now = Date.now(), put = (id, more) => localStorage.setItem('annotate:typed:/:' + id, JSON.stringify(Object.assign(
        { id, kind: 'say', card: 'c' + id, doc: 'review', label: 'Answer or note', text: id + ' word'.repeat(60), start: now, at: now, tab: 'old' }, more)));
        put('sent', { saved: now, sent: now }); put('saved', { saved: now }); put('unsaved', {}); }""")
    _reload(page)
    page.evaluate(FILL, 0)
    _box(page, 1).click()
    page.keyboard.insert_text(LONG)
    left = page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('annotate:typed:')).map(k => k.split(':').pop())")
    assert "unsaved" in left and "sent" not in left
    _reload(page)
    playwright.expect(_box(page, 1)).to_have_value(LONG)


def test_making_room_never_removes_what_another_tab_typed(typed):
    page = typed
    cid = _box(page, 1).get_attribute("data-decision-say-ta")
    page.evaluate("""([cid, text]) => { const now = Date.now(); localStorage.setItem('annotate:drafts:/:review', JSON.stringify({ ['say:' + cid]: text }));
        localStorage.setItem('annotate:typed:/:other', JSON.stringify({ id: 'other', kind: 'say', card: cid, doc: 'review', label: 'Answer or note', text, start: now, at: now, tab: 'other' })); }""",
        [cid, FIRST])
    _reload(page)
    playwright.expect(_box(page, 1)).to_have_value(FIRST)
    page.evaluate(FILL, 0)
    _box(page, 1).click()
    _box(page, 1).evaluate("t => t.setSelectionRange(t.value.length, t.value.length)")
    page.keyboard.insert_text(" " + SECOND)  # fits where the other record is, and begins with its words
    page.wait_for_timeout(500)
    assert FIRST in page.evaluate("() => localStorage.getItem('annotate:typed:/:other') || ''")
    playwright.expect(_box(page, 1)).to_have_value(FIRST + " " + SECOND)
    playwright.expect(page.locator("#typed-here [role=alert]").first).to_contain_text("storage is full or blocked")


@pytest.mark.parametrize("place", [{"anchor_id": "general:v1", "category": "plans", "doc": "plan:alpha"}, {"anchor_id": "d:q1"}],
                         ids=["in a plan", "on a card"])
def test_the_same_words_posted_elsewhere_do_not_prove_general_feedback(typed, place):
    page = typed
    publish_plan_revision(page.directory, "alpha", "<h1>Alpha</h1><p>First plan.</p>", title="Alpha")
    page.locator("#general-feedback-toggle").click()
    _type(page, page.locator("#gf-ta"), FIRST)
    page.wait_for_timeout(3500)  # past any doubt about the clocks
    assert page.evaluate("""body => fetch('./api/comments', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(
        body) }).then(r => r.status)""", {"anchor_label": "Elsewhere", "text": FIRST, "version": "v1", **place}) == 201
    _poll(page)
    page.wait_for_timeout(1500)
    assert "Not saved" in _states(page)[0]


def test_a_save_never_writes_the_record_another_tab_types_in(typed):
    page = typed
    cid = _box(page, 1).get_attribute("data-decision-say-ta")
    page.evaluate("""([cid, text]) => { const now = Date.now(); localStorage.setItem('annotate:drafts:/:review', JSON.stringify({ ['say:' + cid]: text }));
        localStorage.setItem('annotate:typed:/:other', JSON.stringify({ id: 'other', kind: 'say', card: cid, doc: 'review', label: 'Answer or note', text, start: now, at: now, tab: 'other' })); }""",
        [cid, FIRST])
    _reload(page)
    page.evaluate("""() => { window.__wrote = []; const put = Storage.prototype.setItem;
        Storage.prototype.setItem = function (k, v) { __wrote.push(k); return put.call(this, k, v); }; }""")
    _card(page, 1).locator('[data-note-action="add"]').click()
    page.wait_for_function("id => { const d = window.AnnotateDocs.comments().find(c => c.id === id).decision; return d && !d.pending; }", arg=cid)
    page.wait_for_timeout(1500)
    assert "annotate:typed:/:other" not in page.evaluate("() => window.__wrote")
    assert "Saved" in _states(page)[0]
    _reload(page)
    assert "Saved" in _states(page)[0]


def test_general_feedback_in_a_plan_never_takes_the_room_of_the_same_words_in_review(typed):
    page = typed
    publish_plan_revision(page.directory, "alpha", "<h1>Alpha</h1><p>First plan.</p>", title="Alpha")
    _reload(page)
    page.locator("#general-feedback-toggle").click()
    _type(page, page.locator("#gf-ta"), FIRST)
    page.evaluate("() => localStorage.removeItem('annotate:drafts:/:review')")  # another tab cleared it
    page.evaluate("() => window.AA.go({ view: 'plans', plan: 'alpha' })")
    playwright.expect(page.frame_locator("#content-frame").locator("h1")).to_have_text("Alpha")
    ready(page)
    feedback(page)
    if not page.locator("#gf-ta").is_visible():
        page.locator("#general-feedback-toggle").click()
    page.locator("#gf-ta").click()
    page.evaluate(FILL, 0)
    page.keyboard.insert_text(FIRST + " And more.")
    page.wait_for_timeout(500)
    kept = page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('annotate:typed:') && !k.endsWith('~')).map(k => JSON.parse(localStorage.getItem(k)))")
    assert [r["text"] for r in kept if r["doc"] == "review"] == [FIRST]


def test_an_earlier_note_with_the_same_words_does_not_prove_a_new_one(typed):
    page = typed
    words = "Looks good to me"
    _type(page, _box(page, 1), words)
    _card(page, 1).locator('[data-note-action="add"]').click()
    page.wait_for_function("id => { const d = window.AnnotateDocs.comments().find(c => c.id === id).decision; return d && !d.pending; }", arg="question-1")
    _card(page, 1).locator('[data-action="open-card"]').click()
    _type(page, _box(page, 1), words)  # within the three seconds the clocks may differ
    page.wait_for_timeout(3500)
    states = _states(page)
    assert "Not saved" in states[0] and "Saved" in states[1], states
    _card(page, 1).locator('[data-note-action="add"]').click()
    page.wait_for_timeout(2500)
    assert all("Saved" in s for s in _states(page)[:2]), _states(page)


def test_keep_says_yes_only_when_the_device_has_the_text(typed):
    page = typed
    keep = "text => window.AnnotateTyped.keep({ kind: 'note', card: 'question-1', part: 'decision', text })"
    assert page.evaluate(keep, FIRST) is True and page.evaluate(keep, " ") is True
    page.evaluate(FILL, 0)
    assert page.evaluate(keep, LONG) is False


def test_old_records_go_and_the_newest_two_hundred_stay(typed):
    page = typed
    page.evaluate("""() => { const day = 864e5, now = Date.now(), put = (id, more) => localStorage.setItem('annotate:typed:/:' + id,
          JSON.stringify(Object.assign({ id, kind: 'say', card: 'c' + id, label: 'Answer or note', text: 'Record ' + id, start: now, at: now, tab: 'old' }, more)));
        for (let i = 0; i < 210; i++) put('w' + i, { at: now - 8 * day - i, start: now - 8 * day });
        put('week', { at: now - 8 * day - 500, start: now - 8 * day });
        put('sent-old', { saved: now - 2 * day, sent: now - 2 * day });
        put('sent-new', { saved: now - 1000, sent: now - 1000 }); }""")
    page.reload(wait_until="networkidle")
    ready(page)
    left = page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('annotate:typed:')).map(k => k.split(':').pop())")
    assert "sent-new" in left and "sent-old" not in left and "week" not in left
    assert sum(k.startswith("w") for k in left) == 200, json.dumps(sorted(left))
