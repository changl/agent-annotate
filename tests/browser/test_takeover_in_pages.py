"""Where a change on another computer (2.43.9) meets the pages of 50 (#40128): the card shows what goes out, stands once, and
the card he reads stays where it is, also while pages are read, drawn or let go."""
import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_earlier_pages import (  # noqa: F401  visit is a fixture
    EARLIER,
    STATE,
    WIDTHS,
    N,
    _down,
    _whole,
    visit,
)
from test_keep_drafts import _directory, _session
from test_page_budget import _long_history
from test_send_small_fix import _reviewer

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
CARD = f"old-{N - 70}"  # on the second page of 50
LONG = "Words from the other computer. " * 40
FIRST = """() => { const top = document.getElementById('drawer-body').getBoundingClientRect().top;
  const el = [...document.querySelectorAll('#comment-list .citem')].find(e => e.getBoundingClientRect().bottom > top + 1);
  return [el.dataset.commentId, el.getBoundingClientRect().top - top]; }"""
AT = "id => { const e = document.querySelector(`#comment-list [data-comment-id=\"${id}\"]`); return e && e.getBoundingClientRect().top - document.getElementById('drawer-body').getBoundingClientRect().top; }"


def _elsewhere(page, base, card, text):
    _reviewer(base, f"api/comments/{card}/decision", {"verdict": "comment", "text": text, "defer_push": True})
    rows._polls(page)


def _stays(page, was, by=1.5):
    now = page.evaluate(AT, was[0])
    assert now is not None and abs(now - was[1]) <= by, (was, now)


@WIDTHS
def test_a_card_of_a_page_of_50_takes_over_what_another_computer_wrote(visit, width):  # noqa: F811
    page, reads = visit()
    _down(page, 2)
    page.locator("#earlier-search").fill(f"Old question {N - 70}?")
    playwright.expect(page.locator("#sec-body-earlier .citem")).to_have_count(1)  # the search has drawn the list again
    rows._add(page, CARD, "From here")
    page.locator("#earlier-search").fill("")
    page.locator("#sec-body-earlier .citem").nth(20).wait_for()
    _down(page, 5)  # its page of 50 is let go
    page.wait_for_timeout(500)
    was = page.evaluate(FIRST)
    _elsewhere(page, visit.base, CARD, LONG)
    _stays(page, was)
    texts = page.evaluate("id => AnnotateDocs.findComment(id).replies.map(r => r.text)", CARD)
    assert "From here" in texts and any(LONG[:40] in t for t in texts), texts
    rows._shows(page, "1")
    page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
    page.wait_for_timeout(600)
    playwright.expect(page.locator(f'#comment-list [data-comment-id="{CARD}"]')).to_have_count(1)
    assert not _whole(reads)


@WIDTHS
@pytest.mark.parametrize("slow", [False, True], ids=["quiet", "while-pages-load"])
def test_the_card_he_reads_stays_when_one_above_is_taken_over(visit, width, slow):  # noqa: F811
    page, reads = visit()
    rows._add(page, "question-1", "Short")
    if slow:
        def late(route):
            page.wait_for_timeout(1200)
            route.continue_()
        page.context.route("**/comments.json?view=old*", late)
    _down(page, 4)
    if not slow:
        page.wait_for_timeout(600)
    was = page.evaluate(FIRST)
    assert was[0].startswith("old-")
    _elsewhere(page, visit.base, "question-1", LONG)
    page.wait_for_timeout(1500)
    assert page.evaluate("() => AnnotateDocs.findComment('question-1').decision.text").startswith(LONG[:40])
    _stays(page, was)
    drawn = page.evaluate(STATE)["drawn"]
    assert len(drawn) == len(set(drawn)) and not _whole(reads)


def _when(n, minute=0):
    return f"2026-08-{1 + n // 24:02}T{n % 24:02}:{minute:02}:00Z"


def _dated(directory):
    _long_history(directory, N)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    for items in (*store["anchors"].values(), *store["archived"].values()):
        for c in items:
            if str(c["id"]).startswith("old-"):
                c["created_at"] = c["decision"]["ts"] = _when(int(c["id"][4:]))
    path.write_text(json.dumps(store))
    return path


@pytest.mark.parametrize("change", ["one-more", "fifty-more", "one-less"])
@pytest.mark.parametrize("where", ["just-above", "far-above"])
@pytest.mark.parametrize("how", ["desk", "phone", "ipad"])
def test_the_card_he_reads_stays_when_a_page_above_is_read_again(tmp_path, how, where, change):
    """After a Refresh a page of 50 is read again when it is near the screen: at once, or later, as he scrolls back to it."""
    directory = _directory(tmp_path)
    path = _dated(directory)
    with _session(tmp_path, directory, ipad=how == "ipad") as (page, _base, _restart):
        if how == "phone":
            page.set_viewport_size({"width": 390, "height": 844})
            page.reload(wait_until="networkidle")
        ready(page)
        feedback(page)
        page.locator(EARLIER).click()
        page.locator("#sec-body-earlier .citem").first.wait_for()
        _down(page, 4)
        page.wait_for_timeout(600)
        first = int(page.evaluate(FIRST)[0][4:])
        n = first + 4 if where == "just-above" else N - 10  # there: cards above the one he reads, on its page or on the first page
        store = json.loads(path.read_text())
        if change == "one-less":
            for items in (*store["anchors"].values(), *store["archived"].values()):
                items[:] = [c for c in items if c["id"] != f"old-{n}"]
        else:
            for k in range(1 if change == "one-more" else 50):
                when = _when(n, k + 1)
                store["anchors"][f"s:late{k}"] = [{"id": f"late{k}", "anchor_id": f"s:late{k}", "version": "v0", "author": "agent:old", "created_at": when, "replies": [],
                                                   "text": "Asked long ago.", "status": "addressed_by_agent",
                                                   "decision_request": {"prompt": f"late{k}?", "options": [{"id": "accept", "label": "Yes"}]}, "decision": {"verdict": "accept", "ts": when}}]
        path.write_text(json.dumps(store))
        rows._polls(page, 1)
        was = page.evaluate("async () => { await AnnotateDocs.reload(); return (" + FIRST + ")(); }")  # 2.43.8 moves with the press, not after it
        assert was[1] < 60, was  # the cards he reads stay drawn while their page is read again
        page.wait_for_timeout(1500)
        if where == "far-above":  # up until the first page is near the screen and not in view
            page.evaluate("""() => { const b = document.getElementById('drawer-body'), block = document.querySelector('#sec-body-earlier .earlier-block');
                b.scrollTop += block.getBoundingClientRect().bottom - b.getBoundingClientRect().top + 500; }""")
            was = page.evaluate(FIRST)
            page.wait_for_timeout(1500)
        _stays(page, was)
        listed = page.evaluate("() => AnnotateDocs.store().anchors['s:late0'] ? 1 : 0")
        assert listed == (change != "one-less")


@pytest.mark.parametrize("how", ["desk", "phone", "ipad"])
def test_the_card_he_reads_stays_when_a_change_above_is_taller_than_the_view(tmp_path, how):
    """His unsent notes on 30 old cards go out on another computer: the cards leave the top of the list for Earlier feedback."""
    directory = _directory(tmp_path)
    _dated(directory)
    with _session(tmp_path, directory, ipad=how == "ipad") as (page, base, _restart):
        noted = [f"old-{n}" for n in range(0, 60, 2)]  # of the last page: none comes back in view; the odd ones are archived
        for card in noted:
            _reviewer(base, f"api/comments/{card}/decision", {"verdict": "comment", "text": "A note", "defer_push": True})
        if how == "phone":
            page.set_viewport_size({"width": 390, "height": 844})
        page.reload(wait_until="networkidle")
        ready(page)
        feedback(page)
        page.locator(EARLIER).click()
        page.locator("#sec-body-earlier .citem").first.wait_for()
        above = "() => document.querySelector('#comment-list .sec-earlier').getBoundingClientRect().top - document.getElementById('comment-list').getBoundingClientRect().top"
        tall, view = page.evaluate(above), page.evaluate("() => document.getElementById('drawer-body').clientHeight")
        _down(page, 4)
        page.wait_for_timeout(600)
        was = page.evaluate(FIRST)
        _reviewer(base, "api/rounds/submit", {})
        rows._polls(page)
        page.wait_for_timeout(1000)
        assert page.evaluate("ids => ids.every(id => !AnnotateDocs.findComment(id)?.replies.some(r => r.sent_at === null))", noted)
        assert tall - page.evaluate(above) > view, "the change must be taller than the view"
        _stays(page, was)
