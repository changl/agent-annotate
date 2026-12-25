"""Where two repairs meet: a save that is asked again on a slow or dead line (2.43.9), on a card of Earlier feedback, whose page
of 50 cards comes and goes. The save shows on its card all the time, lands once, and no words are lost."""
import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_earlier_pages import (  # noqa: F401  two are fixtures
    EARLIER,
    LAST,
    WIDTHS,
    N,
    _all_of_rest,
    _down,
    before_view_old,
    visit,
)
from test_keep_drafts import _directory, _session
from test_page_budget import _long_history
from test_sure_saves import Line

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
expect = playwright.expect
HOW = pytest.mark.parametrize("how", ["lost", "dead"])
WORDS = "A note on the slow line"
CARD = f"old-{N - 70}"  # on the second page of 50


def _write(page, card, words, save=True):
    opener = page.locator(f'#comment-list [data-comment-id="{card}"] [data-action="open-card"]')
    if opener.count():
        opener.click()
    box = page.locator(f'#comment-list [data-decision-say-ta="{card}"]')
    box.fill(words)
    if save:
        page.locator(f'#comment-list [data-comment-id="{card}"] [data-note-action="add"]').click()
    return box


def _notes(page, card=CARD):
    """How often the words stand on the card, and whether one is still being saved. None: the card is not here."""
    return page.evaluate("""([id, words]) => { const c = AnnotateDocs.findComment(id); if (!c) return null;
        const mine = (c.replies || []).filter(r => r.text === words); return [mine.length, mine.some(r => r.pending)]; }""", [card, WORDS])


def _landed(page, directory, card=CARD):
    page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=30000)
    page.wait_for_function("id => AnnotateDocs.findComment(id) && !AnnotateDocs.findComment(id).replies.some(r => r.pending)", arg=card)
    assert _notes(page, card) == [1, False]
    assert (directory / "comments.json").read_text().count(WORDS) == 1
    expect(page.locator(f'#comment-list [data-comment-id="{card}"]')).to_have_count(1)


def _errors(page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return errors


@HOW
@WIDTHS
def test_a_save_on_an_old_card_stays_while_its_page_goes_and_comes(visit, width, how):  # noqa: F811
    page, reads = visit()
    line, errors = Line(page.context), _errors(page)
    _down(page, 2)
    line.how = how
    _write(page, CARD, WORDS)
    line.wait(page, 1)
    card = page.locator(f'#comment-list [data-comment-id="{CARD}"]')
    expect(card).to_contain_text("aving")
    _down(page, 7)  # its page of 50 is let go
    rows._polls(page, 2)
    assert _notes(page)[0] == 1
    page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
    page.evaluate("() => AnnotateDocs.reload()")  # and read again, with a Refresh
    _down(page, 2)
    assert _notes(page)[0] == 1
    expect(card).to_have_count(1)
    line.how = "good"
    _landed(page, visit.directory)
    rows._shows(page, "1")
    assert not errors and not [r for r in reads if "view=poll" in r]


@HOW
@WIDTHS
@pytest.mark.parametrize("earlier", [False, True], ids=["closed", "earlier-opened"])
def test_a_save_on_an_old_card_goes_on_after_a_reload(visit, width, how, earlier):  # noqa: F811
    page, _reads = visit()
    line, errors = Line(page.context), _errors(page)
    _down(page, 2)
    line.how = how
    _write(page, CARD, WORDS)
    line.wait(page, 1)
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    if earlier:  # the card comes by its name and with its page of 50
        page.locator(EARLIER).click()
        _down(page, 2)
    page.wait_for_function("id => !!AnnotateDocs.findComment(id)", arg=CARD)
    assert _notes(page)[0] == 1
    if how == "dead":  # only this device has the words: they stand on the card, as being saved
        assert _notes(page) == [1, True]
        expect(page.locator(f'#comment-list [data-comment-id="{CARD}"]')).to_contain_text("aving")
    line.how = "good"
    _landed(page, visit.directory)
    rows._shows(page, "1")
    assert not errors


@HOW
@pytest.mark.parametrize("width", [1440], ids=["desk"])
def test_a_save_on_the_last_of_210_held_cards_stays_once(visit, width, how):  # noqa: F811
    page, _reads = visit()
    line, errors = Line(page.context), _errors(page)
    page.locator("#earlier-search").fill("Old question 98?")
    expect(page.locator("#sec-body-earlier .citem")).to_have_count(4)
    line.how = how
    _write(page, LAST, WORDS)
    line.wait(page, 1)
    _all_of_rest(page, width)
    rows._polls(page, 3)
    assert _notes(page, LAST)[0] == 1
    page.evaluate("() => AA.send.close()")
    page.evaluate("() => AnnotateDocs.reload()")
    page.wait_for_timeout(700)
    assert _notes(page, LAST)[0] == 1
    line.how = "good"
    _landed(page, visit.directory, LAST)
    assert not errors


@WIDTHS
def test_a_saved_note_does_not_disturb_the_box_beside_it(visit, width):  # noqa: F811
    """The answer to the save draws its card; the words, the cursor and the place of a box on the same page of 50 stay."""
    page, _reads = visit()
    line, errors = Line(page.context), _errors(page)
    _down(page, 2)
    line.how = "dead"
    _write(page, CARD, WORDS)
    line.wait(page, 1)
    box = _write(page, f"old-{N - 74}", "Half a sentence", save=False)
    box.evaluate("e => { e.focus(); e.setSelectionRange(4, 4); }")
    line.how = "good"
    _landed(page, visit.directory)
    page.keyboard.type(" of", delay=10)
    expect(box).to_have_value("Half of a sentence")
    expect(box).to_be_focused()
    expect(box).to_be_in_viewport()
    assert not errors


@HOW
def test_a_roll_back_with_a_save_under_way_on_an_old_card_loses_no_words(tmp_path, monkeypatch, before_view_old, how):  # noqa: F811
    """2.43.9 is asked again and has them once. 2.43.8 cannot be asked again: it has them, or they return to their box."""
    directory = _directory(tmp_path)
    _long_history(directory, 120)
    with _session(tmp_path, directory) as (page, base, restart):
        line, errors = Line(page.context), _errors(page)
        page.locator(EARLIER).click()
        card = page.locator('#sec-body-earlier [data-action="open-card"]').first.evaluate("e => e.closest('.citem').dataset.commentId")
        line.how = how
        _write(page, card, WORDS)
        line.wait(page, 1)
        line.how = "dead"  # nothing is on its way to the server while it is replaced
        page.wait_for_timeout(500)
        monkeypatch.setenv("PYTHONPATH", before_view_old)
        restart()
        repeats = page.request.get(base + "api/saved?id=x").status == 200
        line.how = "good"
        page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=30000)
        page.wait_for_timeout(1000)
        there = (directory / "comments.json").read_text().count(WORDS)
        if repeats or how == "lost":
            assert there == 1
        else:
            drafts = json.loads(page.evaluate("() => localStorage.getItem('annotate:drafts:/:review') || '{}'"))
            assert there == 0 and drafts[f"say:{card}"] == WORDS
            expect(page.locator(f'#comment-list [data-decision-say-ta="{card}"]')).to_have_value(WORDS)
        assert not errors, errors
