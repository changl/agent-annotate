"""#40118: words typed in the open note editor (the pencil on an answered card) stay there through
slow reads, late saves and redraws. Real keys at five a second; replays the record of #40117."""

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page
from test_send_small_fix import _drafts, _page, _stored

from agent_annotate.sync_server import WEB_DIR

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
PLACES = pytest.mark.parametrize("place, width", [("document", 1440), ("list", 1440), ("document", 390), ("list", 390)],
                                 ids=["document-desk", "list-desk", "document-phone", "list-phone"])
ID = "question-1"
S1 = "We can take the first part now."
MORE = " And after a careful check of all the facts we can skip the second part."
S2 = "my comments have gone again, so i'm typing them over again."

# The server gets each request at once; its answer reaches the page `read` or `save` ms later, or never
# if the page gives up first (its own limits: 10 s for a read, 15 s for a save). Both windows post.
SLOW = """(() => { const real = window.fetch;
  window.fetch = (url, o = {}) => {
    const slow = window.top.__slow || {}, u = String(url && url.url || url), post = (o.method || 'GET') !== 'GET';
    const ms = u.includes('comments.json') ? slow.read : post && u.includes('/decision') ? slow.save : 0;
    if (!ms) return real(url, o);
    return new Promise((ok, no) => {
      if (o.signal) o.signal.addEventListener('abort', () => no(o.signal.reason));
      real(url, { ...o, signal: undefined }).then(r => setTimeout(() => ok(r), ms), no);
    });
  }; })()"""


def _open(page, place, width):
    page.set_viewport_size({"width": width, "height": 900})
    page.set_default_timeout(20000)
    page.add_init_script(SLOW)
    page.reload(wait_until="networkidle")
    ready(page)
    if place == "list":
        feedback(page)
        return page.locator(f'#comment-list [data-comment-id="{ID}"]')
    if width < 1024:
        page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
    return page.frame_locator("#content-frame").locator(f'[data-strip-item="{ID}"]')


def _slow(page, **ms):
    page.evaluate("ms => { window.__slow = ms; }", ms)


def _answer(page, card, place, text):
    box = card.locator(f'[data-decision-say-ta="{ID}"]')
    box.click()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type(text, delay=20)
    card.locator('[data-decision-action="comment"]' if place == "document" else '[data-note-action="add"]').click()


def _type_on(page, card):
    """The pencil on the answer just given, then MORE at five keys a second."""
    card.locator('[data-note-action="edit"][data-key="decision"]').click()
    editor = card.locator("[data-note-edit]")
    editor.click()
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.press("End")
    page.keyboard.type(MORE, delay=200)
    return editor


def _answer_now(directory):
    return (_stored(directory, 1).get("decision") or {}).get("text")


def _save_editor(page, card, directory, text):
    _slow(page)
    card.locator('[data-note-action="save"]').click()
    page.wait_for_function("([id, text]) => { const d = window.AnnotateDocs.comments().find(c => c.id === id).decision; return d && !d.pending && d.text === text; }",
                           arg=[ID, text])
    page.wait_for_timeout(500)
    assert _answer_now(directory) == text
    assert card.locator("[data-note-edit]").count() == 0


@PLACES
@pytest.mark.parametrize("read", [3000, 12000], ids=["read-3s", "read-given-up"])
def test_a_slow_read_never_takes_the_editor_or_the_cursor(tmp_path, monkeypatch, place, width, read):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        card = _open(page, place, width)
        _slow(page, read=read, save=1000)
        _answer(page, card, place, S1)
        editor = _type_on(page, card)
        assert editor.input_value() == S1 + MORE
        page.keyboard.type("!")  # the cursor is still in it, at the end
        assert editor.input_value() == S1 + MORE + "!"
        _save_editor(page, card, directory, S1 + MORE + "!")


@PLACES
def test_an_opened_card_keeps_the_cursor_too(tmp_path, monkeypatch, place, width):
    """The save is confirmed, the card opened by hand and the pencil pressed while the read is on its way."""
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        card = _open(page, place, width)
        _slow(page, read=5000)
        _answer(page, card, place, S1)
        page.wait_for_timeout(600)
        if place == "list" and card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        editor = _type_on(page, card)
        assert editor.input_value() == S1 + MORE
        _save_editor(page, card, directory, S1 + MORE)


@PLACES
def test_a_save_confirmed_too_late_never_takes_the_editor(tmp_path, monkeypatch, place, width):
    """#40117: the server has S1, but the page gave up on its answer after 15 s, in the middle of a word."""
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        card = _open(page, place, width)
        _slow(page, read=3000, save=17000)
        _answer(page, card, place, S1)
        editor = _type_on(page, card)
        page.wait_for_function("id => !window.AnnotateDocs.comments().find(c => c.id === id).decision", arg=ID)  # given up
        page.keyboard.type(" The rest too.", delay=200)
        assert editor.input_value() == S1 + MORE + " The rest too."
        assert _answer_now(directory) == S1
        _save_editor(page, card, directory, S1 + MORE + " The rest too.")


@PLACES
def test_a_failed_choice_with_a_note_goes_again_with_its_choice(tmp_path, monkeypatch, place, width):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        card = _open(page, place, width)
        page.route("**/decision*", lambda route: (page.wait_for_timeout(1500), route.abort("failed")), times=1)
        box = card.locator(f'[data-decision-say-ta="{ID}"]')
        box.click()
        page.keyboard.type("with care", delay=20)
        card.locator('[data-decision-action="custom"][data-option-id="now"]').click()
        card.locator('[data-note-action="edit"][data-key="decision"]').click()
        editor = card.locator("[data-note-edit]")
        editor.click()
        page.keyboard.press("End")
        page.wait_for_function("id => !window.AnnotateDocs.comments().find(c => c.id === id).decision", arg=ID)
        page.keyboard.type(", please", delay=20)
        assert editor.input_value() == "with care, please"
        _save_editor(page, card, directory, "Ship now\n\nwith care, please")
        assert _stored(directory, 1)["decision"]["option_id"] == "now"


@PLACES
def test_a_note_saved_during_a_slow_save_is_not_put_back_in_its_box(tmp_path, monkeypatch, place, width):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        card = _open(page, place, width)
        _answer(page, card, place, S1)
        page.wait_for_timeout(1500)
        for opener in ('[data-action="open-card"]', '[data-decision-action="unfold"]'):
            if card.locator(opener).count():
                card.locator(opener).click()
        box = card.locator(f'[data-decision-say-ta="{ID}"]')
        box.click()
        page.keyboard.type(S2, delay=20)
        card.locator('[data-note-action="edit"][data-key="decision"]').click()
        card.locator("[data-note-edit]").click()
        page.keyboard.press("End")
        page.keyboard.type(" Done.", delay=20)
        _slow(page, read=3000)
        card.locator('[data-note-action="save"]').click()
        assert box.input_value() == S2  # the answer saved again leaves the box alone
        card.locator('[data-note-action="add"]').click()
        page.wait_for_timeout(8000)
        c = _stored(directory, 1)
        assert c["decision"]["text"] == S1 + " Done." and [r["text"] for r in c["replies"]].count(S2) == 1
        assert "say:" + ID not in _drafts(page)
        assert page.evaluate("() => window.AnnotateDocs.items('review').map(i => i.answer)") == [S1 + " Done."]


@pytest.mark.skipif(not (WEB_DIR / "typed.js").exists(), reason="needs the list of typed texts (typed.js) to offer it")
@pytest.mark.parametrize("reload", [False, True], ids=["open", "reload"])
@PLACES
def test_a_replaced_answers_editor_never_covers_the_newer_one(tmp_path, monkeypatch, place, width, reload):
    """#40117: S1 was being edited when S2 was given instead. S2 shows; the older words are offered, not reopened."""
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        card = _open(page, place, width)
        _slow(page, save=17000)
        _answer(page, card, place, S1)
        _type_on(page, card)
        page.wait_for_function("id => !window.AnnotateDocs.comments().find(c => c.id === id).decision", arg=ID)
        _slow(page)
        _answer(page, card, place, S2)
        page.wait_for_timeout(1500)
        if reload:
            page.reload(wait_until="networkidle")
            ready(page)
            if place == "list":
                feedback(page)
            page.wait_for_timeout(1000)
        for opener in ('[data-action="open-card"]', '[data-decision-action="unfold"]'):
            if card.locator(opener).count():
                card.locator(opener).click()
        assert _answer_now(directory) == S2
        assert card.locator("[data-note-edit]").count() == 0
        offered = card.locator("[data-typed-lost]")
        playwright.expect(offered).to_contain_text(S1 + MORE)
        offered.get_by_text("Put it back").click()
        page.wait_for_timeout(500)
        # The answer is another one now, so they go in the box for a new note, never over it.
        assert card.locator(f'[data-decision-say-ta="{ID}"]').input_value() == S1 + MORE
        assert _answer_now(directory) == S2


def test_closing_a_replaced_editor_leaves_another_tabs_newer_text(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["queued"], directory=_page(tmp_path)) as (page, directory, _, _):
        card = _open(page, "list", 1440)
        _answer(page, card, "list", S1)
        page.wait_for_timeout(1500)
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        _type_on(page, card)
        newer = S1 + MORE + " Typed on in the other tab."
        page.evaluate("""([id, text]) => { const k = Object.keys(localStorage).find(k => k.startsWith('annotate:drafts:') && k.endsWith(':review'));
            localStorage.setItem(k, JSON.stringify({ ...JSON.parse(localStorage.getItem(k)), ['note:' + id + '|decision']: text })); }""", [ID, newer])
        card.locator(f'[data-decision-say-ta="{ID}"]').click()
        page.keyboard.type(S2, delay=20)
        card.locator('[data-decision-action="change"]').click()
        card.locator('[data-options] [data-decision-action="comment"]').click()
        page.wait_for_timeout(1500)
        assert _answer_now(directory) == S1 + "\n\n" + S2
        assert _drafts(page)[f"note:{ID}|decision"] == newer
