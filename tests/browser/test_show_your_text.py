"""agent-annotate-ky7t: after Refresh to a new version the page does not scroll to the reviewer's unsent text by itself. The line
beside Send says that it is still here, only when it is off the screen for certain, and Show brings it in the list, once."""

import json

import pytest
from single_page import CHROME, feedback
from test_box_with_words_stays import ANSWERED, LATER, _leave, _place
from test_box_with_words_stays_more import (
    _answered_comment,
    _edit,
    _general,
    _mine,
    _reply,
    _request,
    _submit,
)
from test_explicit_send_browser import wait_sends
from test_other_plan import _go, plans  # noqa: F401
from test_send_small_fix import N, _agent, _publish, _reviewer
from test_send_window_rows import _computers, _polls

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
WORDS = "My own words"
LINE = """() => { const e = [...document.querySelectorAll('#send-note, #round-bar-sub')].find(e => e.getClientRects().length); return e ? e.textContent : ''; }"""
AT = """() => [document.getElementById('drawer-body').scrollTop, document.getElementById('content-frame').contentWindow.scrollY].map(Math.round)"""
# The words on the screen in the list: in a box, offered on a card, above the list, or in the row of general feedback.
SEEN = """words => [...document.querySelectorAll('#drawer-body textarea, #comment-list [data-typed-lost], #comment-list .kept-draft p')].some(e => {
    if (!(e.dataset.text || e.value || e.textContent).includes(words) || !e.checkVisibility()) return false;
    const r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 20))); })"""
DRAWN = "() => !!document.getElementById('content-frame').contentDocument.querySelector('[data-strip-item]')"


def _type(page, box):
    box.click()
    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.type(WORDS, delay=5)
    page.wait_for_timeout(600)
    _leave(page)


def _refresh(tmp_path, directory, base, page, version="v2", **asked):
    """A new version, and the reviewer's press on Refresh: on a phone with the list closed, on a desk with the list at its top."""
    page.evaluate("() => { window.AnnotateDocs.setMobileSheetOpen(false); document.getElementById('drawer-body').scrollTop = 0; }")
    _publish(tmp_path, directory, base, version, **asked)
    _polls(page, 1)
    page.locator("#aa-fresh").click()
    page.wait_for_function("v => { const f = document.getElementById('content-frame'); return f.dataset.version === v && f.contentDocument.URL.includes('v=' + v); }", arg=version)
    page.wait_for_function(DRAWN)


def _says(page, line):
    page.wait_for_function(f"line => ({LINE})() === line", arg=line, timeout=30000)


def _says_nothing(page):
    """Longer than the second it looks for, with a check in between."""
    _polls(page, 3)
    page.wait_for_timeout(1500)
    assert "still here" not in page.evaluate(LINE)


def _show(page):
    page.locator(".is-away button").locator("visible=true").click()


@WIDTHS
@pytest.mark.parametrize("place", ["list", "document"])
def test_the_page_moves_only_when_show_is_pressed(tmp_path, monkeypatch, place, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        page = computer()
        _type(page, _place(page, place, f"question-{N - 1}", width))
        _refresh(tmp_path, directory, base, page)
        _says(page, "Your text is still here. Show")
        _polls(page, 2)
        assert page.evaluate(AT) == [0, 0]  # nothing scrolled by itself
        assert not page.evaluate(SEEN, WORDS)
        _show(page)
        page.wait_for_function(SEEN, arg=WORDS)
        assert "still here" not in page.evaluate(LINE)
        at = page.evaluate(AT)
        _polls(page, 3)
        assert page.evaluate(AT) == at and page.evaluate(SEEN, WORDS)  # and nothing follows


@WIDTHS
def test_it_goes_when_the_text_comes_into_view(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        page = computer()
        _type(page, _place(page, "document", f"question-{N - 1}", width))
        _refresh(tmp_path, directory, base, page)
        _says(page, "Your text is still here. Show")
        page.frame_locator("#content-frame").locator("[data-typed-lost]").first.evaluate("e => e.scrollIntoView({ block: 'center' })")
        page.wait_for_function(f"() => !({LINE})().includes('still here')", timeout=10000)
        page.evaluate("() => document.getElementById('content-frame').contentWindow.scrollTo(0, 0)")
        _says_nothing(page)  # said once


@WIDTHS
@pytest.mark.parametrize("then", ["pressed", "passed over"])
def test_it_is_said_once_for_the_same_words(tmp_path, monkeypatch, then, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        page = computer()
        card, line = f"question-{N - 1}", "Your text is still here. Show"
        _type(page, _place(page, "list", card, width))
        _refresh(tmp_path, directory, base, page)
        _says(page, line)
        if then == "pressed":
            _show(page)
        _refresh(tmp_path, directory, base, page, "v3")
        _says_nothing(page)
        feedback(page)
        box = _place(page, "list", card, width)
        box.click()
        page.keyboard.press("ControlOrMeta+End")
        page.keyboard.type(" and more", delay=5)
        page.wait_for_timeout(600)
        _leave(page)
        _refresh(tmp_path, directory, base, page, "v4")
        _says(page, line)  # other words


@WIDTHS
def test_a_text_that_stood_in_no_box_is_not_named(tmp_path, monkeypatch, width):
    """One that is only offered on its card, as one from an earlier day can be, stays in "Typed on this device"."""
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        page = computer()
        _type(page, _place(page, "list", f"question-{N - 1}", width))
        page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('annotate:drafts:')).forEach(k => localStorage.removeItem(k))")
        page.reload(wait_until="networkidle")
        page.wait_for_function("() => document.querySelector('#typed-here .typed-n')?.textContent === '1 not saved'")
        _refresh(tmp_path, directory, base, page)
        _says_nothing(page)


@WIDTHS
@pytest.mark.parametrize("why", ["in view", "covered"])
def test_it_says_nothing_when_it_is_in_view_or_not_certain(tmp_path, monkeypatch, why, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        page = computer()
        _type(page, _place(page, "document", f"question-{N - 1}", width))
        # The new document stands at its text at once, as when that is near its top.
        page.context.add_init_script("""if (window !== top) addEventListener('load', () => { const t = setInterval(() => {
            const e = document.querySelector('[data-typed-lost]'); if (e) { clearInterval(t); e.scrollIntoView({ block: 'center' }); } }, 10); });""")
        if why == "covered":
            page.evaluate("""() => { const f = document.getElementById('content-frame').getBoundingClientRect(), d = document.createElement('div');
                d.style.cssText = 'position:fixed;z-index:150;pointer-events:auto;left:' + f.left + 'px;top:' + (f.top + 40) + 'px;width:' + f.width + 'px;height:' + (f.height - 40) + 'px';
                document.body.append(d); }""")
        _refresh(tmp_path, directory, base, page)
        _says_nothing(page)


# What became of the card meanwhile: (the box, what is there before, what happens elsewhere, the line; None: it says nothing).
def _meanwhile(base):
    question, last = f"question-{N - 1}", "Your text is still here. Show"
    decide = lambda body: (_reviewer(base, f"api/comments/{question}/decision", body), _submit(base))  # noqa: E731
    asked = lambda: question  # noqa: E731
    say = lambda page, card: _place(page, "list", card, page.viewport_size["width"])  # noqa: E731
    return {
        "the same words sent": (say, asked, lambda c: decide({**ANSWERED, "text": WORDS}), None),
        "another answer sent": (say, asked, lambda c: decide(LATER), last),
        "withdrawn": (say, asked, lambda c: _agent(base, f"api/comments/{c}", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT"), last),
        "resolved": (_reply, lambda: _answered_comment(base), lambda c: _request(base, f"api/comments/{c}/accept", {}), last),
        "archived": (_reply, lambda: _answered_comment(base), lambda c: _request(base, f"api/comments/{c}/archive", {}), last),
        "deleted": (_edit, lambda: _mine(base), lambda c: _request(base, f"api/comments/{c}", {}, method="DELETE"), "Your text is still here. Show"),
        "general feedback": (_general, lambda: None, lambda c: None, "Your text is still here. Show"),
    }


@WIDTHS
@pytest.mark.parametrize("event", ["the same words sent", "another answer sent", "withdrawn", "resolved", "archived", "deleted", "general feedback"])
def test_what_became_of_the_card(tmp_path, monkeypatch, event, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        open_box, before, happens, line = _meanwhile(base)[event]
        card = before()
        page = computer()
        _type(page, open_box(page, card))
        if line is None:
            page.wait_for_timeout(3500)  # the same words count as saved only when they came later than this after the last key
        happens(card)
        asked = {"numbers": set(range(1, N + 1)) - {N - 1}} if event == "withdrawn" else {}
        if width == 1440 and event in ("deleted", "general feedback"):  # its place is at the top of the list: another tab of the rail stands there
            page.evaluate("() => AA.rail.setTab('history')")
        _refresh(tmp_path, directory, base, page, **asked)
        if line is None:
            _says_nothing(page)
            return
        _says(page, line)
        _show(page)
        page.wait_for_function(SEEN, arg=WORDS)


def test_two_deleted_comments_with_the_same_words(tmp_path, monkeypatch):
    """Review 34: Show goes to the one typed last, known by its id. The words name neither."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        first, last = _mine(base, "One"), _mine(base, "Two")
        page = computer()
        for card in (first, last):
            _type(page, _edit(page, card))
        for card in (first, last):
            _request(base, f"api/comments/{card}", {}, method="DELETE")
        page.evaluate("() => AA.rail.setTab('history')")
        _refresh(tmp_path, directory, base, page)
        _says(page, "Your text is still here. Show")
        _show(page)
        at = page.evaluate("() => [document.activeElement.className, document.activeElement.querySelector('[data-kept-delete]')?.dataset.keptDelete]")
        assert at == ["kept-draft", f"edit:{last}"]  # the row, never its button: that one deletes


@WIDTHS
@pytest.mark.parametrize("old", ["resolved", "open"])
def test_a_number_that_went_to_another_question(tmp_path, monkeypatch, old, width):
    """Review 34, second look: a note typed on #13, then #13 is another question. With the old card resolved the page offers the
    text on the other one: Show never goes there. With the old card still open the text is in its box, and Show goes to it."""
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        card = f"question-{N - 1}"
        _reviewer(base, f"api/comments/{card}/decision", ANSWERED)
        _submit(base)
        page = computer()
        _type(page, _place(page, "list note", card, width))
        if old == "resolved":
            _agent(base, f"api/comments/{card}", {"status": "resolved_in_version", "resolved_in_version": "v1", "resolution_anchor_id": "s:checks"}, method="PUT")
        _refresh(tmp_path, directory, base, page, changed={N - 1: lambda r: dict(r, prompt="Who writes the notes for the release?")})
        if old == "resolved":
            page.wait_for_function("() => document.querySelector('#comment-list [data-typed-lost]')")
            assert page.evaluate("() => document.querySelector('#comment-list [data-typed-lost]').closest('[data-comment-id]').dataset.commentId") != card
            _says_nothing(page)
            return
        _says(page, "Your text is still here. Show")
        _show(page)
        page.wait_for_function(SEEN, arg=WORDS)
        assert page.evaluate("""words => [...document.querySelectorAll('#comment-list textarea')].filter(e => e.value === words)
            .map(e => e.closest('[data-comment-id]').dataset.commentId)""", WORDS) == [card]


@WIDTHS
def test_the_same_feedback_in_two_plans(plans, width):  # noqa: F811
    """Review 34: the words are in the box of both plans; each plan leads only to its own text."""
    page, directory = plans
    for plan in ("alpha", "beta"):
        _go(page, "plans", plan)
        _type(page, _general(page, None))
    publish_plan_revision(directory, "beta", "<h1>beta 3</h1><p>Plan.</p>", title="Beta")
    _polls(page, 2)
    page.evaluate("width => width < 1024 ? AnnotateDocs.setMobileSheetOpen(false) : AA.rail.setTab('history')", width)
    page.locator("#aa-fresh").click()
    page.wait_for_function("() => document.getElementById('content-frame').dataset.version === 'v3'")
    _says(page, "Your text is still here. Show")
    _go(page, "plans", "alpha")
    assert "still here" not in page.evaluate(LINE)
    page.locator("#typed-here .gf-row").click()
    show = page.locator("#typed-here .typed-item button", has_text="Show")
    playwright.expect(show).to_have_count(1)  # that of alpha
    show.click()
    page.wait_for_function(SEEN, arg=WORDS)
    assert page.evaluate("() => AnnotateDocs.planId()") == "alpha"
    assert page.evaluate("() => document.activeElement.id === 'gf-ta'") == (width == 1440)  # no keyboard on a phone


@WIDTHS
def test_what_send_says_goes_first(tmp_path, monkeypatch, width):
    """A round on its way or refused is never covered, also when it comes after the line."""
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, sends):
        page = computer()
        _type(page, _place(page, "document", f"question-{N - 1}", width))
        _reviewer(base, "api/comments/question-1/decision", ANSWERED)
        _submit(base)
        journal = tmp_path / "state/deliveries/sandbox/review.json"
        wait_sends(sends, 1)

        def stage(name):
            while not journal.exists() or "stages" not in journal.read_text():  # written after the answer to the Send
                page.wait_for_timeout(50)
            data = json.loads(journal.read_text())
            next(iter(data["deliveries"].values()))["receipt"]["prompt"]["stages"] = [name]
            journal.write_text(json.dumps(data))
        stage("queued")
        _refresh(tmp_path, directory, base, page)
        _says_nothing(page)  # the agent does not have the round yet
        stage("input_accepted")
        line = "Your text is still here. Show"
        _says(page, line)
        for said in ("Still sending, you can go on.", "The Send did not go out. Press Send again."):
            page.evaluate("text => window.AA.send.note(text, 'is-queued', 3000)", said)
            _says(page, said)
            _says(page, line)  # when that is over


@WIDTHS
def test_show_beside_copy_in_typed_on_this_device(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, _base, _sends):
        page = computer()
        _type(page, _place(page, "list", f"question-{N - 1}", width))
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
        page.locator("#typed-here .gf-row").click()
        assert not page.evaluate(SEEN, WORDS)
        page.locator("#typed-here .typed-item button", has_text="Show").click()
        page.wait_for_function(SEEN, arg=WORDS)
