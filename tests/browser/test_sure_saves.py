"""25 December: on a slow line the server had every answer, the page called each one failed and opened its card again.
No answer is not a failure: the page asks again by itself until it knows, for a save and for a Send. Made-up page."""
import re

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import _agent, _card, _open_send, _page, _rounds, _store

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WORDS = "Only if QA passes, and tell me first"
POSTS = re.compile(r"/api/(comments|rounds/submit|push-session)")


class Line:
    """The line between page and server. "lost": the server gets each save, its answer never arrives. "dead": nothing arrives."""

    def __init__(self, context, glob=POSTS):
        self.how, self.asked = "good", []
        context.route(glob, self._take)

    def _take(self, route):
        if route.request.method == "GET":
            return route.fallback()
        self.asked.append(route.request.url.split("/api/")[1])
        if self.how == "good":
            return route.fallback()
        if self.how == "lost":
            route.fetch()
        return route.abort("failed")

    def wait(self, page, count):
        for _ in range(400):
            if len(self.asked) >= count:
                return
            page.wait_for_timeout(25)
        raise AssertionError(f"asked {self.asked}, wanted {count}")


def _press(page, n, how):
    card = _card(page, n)
    if how != "choice":
        card.locator(f'[data-decision-say-ta="question-{n}"]').fill(f"{n}. {WORDS}")
    if how == "words":
        card.locator('[data-note-action="add"]').first.click()
    else:
        card.locator('[data-decision-action="custom"][data-option-id="now"]').first.click()


def _is_answered(page, n, tag="Saving…"):
    """The card shows the answer as given, with `tag`; nothing on it is open or in a box, and nothing says failed."""
    page.wait_for_function("""([id, tag]) => { const c = document.querySelector('#comment-list [data-comment-id="' + id + '"]');
        return c && c.innerText.includes(tag); }""", arg=[f"question-{n}", tag])
    seen = page.evaluate("""id => { const c = document.querySelector('#comment-list [data-comment-id="' + id + '"]');
        return [c.querySelectorAll('[data-options] button:not([disabled])').length, c.querySelector('[data-decision-say-ta]')?.value || '', c.innerText]; }""", f"question-{n}")
    assert seen[0] == 0 and seen[1] == "", seen
    assert not re.search(r"ailed|try again|Not saved", seen[2]), seen


def _saved(page, *cards):
    page.wait_for_function("""ids => ids.every(id => { const c = window.AnnotateDocs.comments().find(c => c.id === id);
        return c && c.decision && !c.decision.pending; })""", arg=[f"question-{n}" for n in cards], timeout=30000)


def _once(directory, n, how):
    card = next(c for c in _store(directory) if c["id"] == f"question-{n}")
    words = f"{n}. {WORDS}"
    assert card["decision"]["text"] == {"choice": "Ship now", "words": words, "both": "Ship now\n\n" + words}[how]
    assert not card.get("decision_history") and "revised" not in str(card.get("replies"))
    assert str(card.get("replies")).count(WORDS) <= 1


def _open(page, width):
    page.set_viewport_size({"width": width, "height": 960})
    ready(page)
    feedback(page)


def _sent(page):
    page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=45000)


SERIES = [(1, "choice"), (2, "both"), (3, "words"), (4, "both"), (5, "choice")]


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("how", ["lost", "dead"])
def test_five_answers_and_one_send_without_an_answer_from_the_server(tmp_path, monkeypatch, width, how):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        line = Line(page.context)
        _open(page, width)
        line.how = how
        for n, what in SERIES:
            _press(page, n, what)
            _is_answered(page, n)
        line.wait(page, 10)
        for n, _ in SERIES:
            _is_answered(page, n)
        _open_send(page, width)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => /still under way/.test(document.getElementById('round-confirm-sub').textContent)")
        assert not _rounds(directory)
        line.how = "good"
        page.wait_for_function("() => window.AnnotateDocs.comments().every(c => !c.decision || !c.decision.pending)", timeout=30000)
        _sent(page)
        wait_sends(sends, 1)
        for n, what in SERIES:
            _once(directory, n, what)
        (sent,) = _rounds(directory)
        assert [a["comment_id"] for a in sent["answers"]] == [f"question-{n}" for n, _ in SERIES]
        assert len([p for p in line.asked if p.startswith("rounds")]) == 1
        assert page.evaluate("() => Object.keys(localStorage).filter(k => /^annotate:(saves|send):/.test(k))") == []


@pytest.mark.parametrize("how", ["lost", "dead"])
def test_the_send_itself_gets_no_answer(tmp_path, monkeypatch, how):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        line = Line(page.context, re.compile(r"/api/rounds/submit"))
        _open(page, 1440)
        for n in (1, 2):
            _press(page, n, "both")
        _saved(page, 1, 2)
        line.how = how
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => /Not known yet whether this Send arrived/.test(document.getElementById('round-confirm-sub').textContent)", timeout=20000)
        assert page.locator("#round-submit-btn").is_disabled() and len(line.asked) > 1
        line.how = "good"
        _sent(page)
        wait_sends(sends, 1)
        (sent,) = _rounds(directory)
        assert len(sent["answers"]) == 2 and len(sent["receipt"]) == 2


@pytest.mark.parametrize("how", ["lost", "dead"])
@pytest.mark.parametrize("cut", ["save", "send-waits", "send"])
def test_the_tab_is_loaded_again_before_the_answer(tmp_path, monkeypatch, cut, how):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        line = Line(page.context, re.compile(r"/api/rounds/submit") if cut == "send" else POSTS)
        _open(page, 1440)
        if cut != "send":
            line.how = how
        for n, what in SERIES[1:3]:
            _press(page, n, what)
            if cut != "send":
                _is_answered(page, n)
        if cut == "send":
            _saved(page, 2, 3)
            line.how = how
        if cut != "save":
            _open_send(page, 1440)
            page.locator("#round-submit-btn").click()
        line.wait(page, 2)
        page.reload()
        ready(page)
        if cut == "save":
            feedback(page)
            for n, _ in SERIES[1:3]:
                _is_answered(page, n)
        else:
            page.wait_for_function("() => document.querySelector('#round-confirm-backdrop.vis')")
        line.how = "good"
        if cut == "save":
            _saved(page, 2, 3)
            assert not _rounds(directory)
        else:
            _sent(page)
            wait_sends(sends, 1)
            (sent,) = _rounds(directory)
            assert [a["comment_id"] for a in sent["answers"]] == ["question-2", "question-3"]
        for n, what in SERIES[1:3]:
            _once(directory, n, what)
        assert page.evaluate("() => Object.keys(localStorage).filter(k => /^annotate:(saves|send):/.test(k))") == []


def test_a_slow_line_says_so_and_a_note_shows_at_once(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        line = Line(page.context)
        _open(page, 1440)
        _press(page, 1, "choice")
        _saved(page, 1)
        page.wait_for_timeout(500)
        page.evaluate("""() => document.querySelector('#comment-list [data-comment-id="question-1"] [data-action="open-card"]')?.click()""")
        line.how = "lost"
        box = _card(page, 1).locator('[data-decision-say-ta="question-1"]')
        box.fill(WORDS)
        _card(page, 1).locator('[data-note-action="add"]').first.click()
        page.wait_for_function("""words => { const t = document.querySelector('#comment-list [data-comment-id="question-1"]').innerText;
            return t.includes(words) && t.includes('Saving…'); }""", arg=WORDS)
        assert box.input_value() == ""
        page.wait_for_function("""() => document.querySelector('#comment-list [data-comment-id="question-1"]').innerText.includes('Still saving, the line is slow')""", timeout=15000)
        line.how = "good"
        page.wait_for_function("""() => !/aving/.test(document.querySelector('#comment-list [data-comment-id="question-1"]').innerText)""", timeout=20000)
        card = next(c for c in _store(directory) if c["id"] == "question-1")
        assert [r["text"] for r in card["replies"]].count(WORDS) == 1


def test_a_refusal_gives_the_card_back_with_its_reason(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        _open(page, 1440)
        page.route("**/decision*", lambda route: route.fulfill(status=409, content_type="application/json", body='{"error":"this card was closed"}'))
        _press(page, 2, "both")
        page.wait_for_function("""() => document.querySelector('#comment-list [data-comment-id="question-2"]').innerText.includes('Not saved: this card was closed')""")
        assert _card(page, 2).locator('[data-decision-say-ta="question-2"]').input_value() == f"2. {WORDS}"
        assert _card(page, 2).locator('[data-option-id="now"]').first.is_enabled()


def test_two_tabs_ask_for_the_same_save(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (first, directory, _, sends):
        base, device = first.url.split("#")[0], first.context.browser.new_context()
        line, page, other = Line(device), device.new_page(), device.new_page()
        page.goto(base)
        _open(page, 1440)
        line.how = "dead"
        _press(page, 2, "both")
        _is_answered(page, 2)
        other.goto(base)  # opened while the save is on its way: both ask, the server takes it once
        _open(other, 1440)
        _is_answered(other, 2)
        line.how = "good"
        _saved(page, 2)
        _saved(other, 2)
        _once(directory, 2, "both")
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        _sent(page)
        wait_sends(sends, 1)
        assert len(_rounds(directory)) == 1 and len(_rounds(directory)[0]["answers"]) == 1


def test_an_older_answer_kept_here_never_goes_over_a_newer_one(tmp_path, monkeypatch):
    """The tab was closed before the answer arrived; meanwhile the card was answered on another computer."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base, line = page.url.split("#")[0], Line(page.context)
        _open(page, 1440)
        line.how = "dead"
        _press(page, 2, "both")
        _is_answered(page, 2)
        page.goto("about:blank")
        line.how = "good"
        other = page.context.browser.new_context().new_page()
        other.goto(base)
        _open(other, 1440)
        _card(other, 2).locator('[data-decision-action="custom"][data-option-id="later"]').first.click()
        _saved(other, 2)
        page.goto(base)
        _open(page, 1440)
        page.wait_for_timeout(1500)
        card = next(c for c in _store(directory) if c["id"] == "question-2")
        assert card["decision"]["text"] == "Ship later" and not card.get("decision_history")
        assert f"2. {WORDS}" in str(page.evaluate("() => Object.values(localStorage)"))
