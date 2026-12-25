"""25 December: on a slow line the server had every answer, the page called each one failed and opened its card again.
No answer is not a failure: the page asks again by itself until it knows, for a save and for a Send. Made-up page."""
import json
import re
import subprocess
import tarfile
from pathlib import Path

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_keep_drafts import _directory, _session
from test_page_budget import _long_history
from test_send_small_fix import _agent, _box, _card, _open_send, _page, _publish, _reviewer, _rounds, _store
from test_what_goes_is_shown import _change

from agent_annotate.copy_state import save_copy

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


def _box_empty(page, n):
    return not page.evaluate("n => (JSON.parse(localStorage.getItem('annotate:drafts:/:review') || '{}')['say:question-' + n] || '')", n)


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
        page.wait_for_function("() => /The Send follows by itself/.test(document.getElementById('round-confirm-sub').textContent)")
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
        line, errors = Line(page.context, re.compile(r"/api/rounds/submit")), []
        page.on("pageerror", lambda e: errors.append(str(e)))
        _open(page, 1440)
        for n in (1, 2):
            _press(page, n, "both")
        _saved(page, 1, 2)
        line.how = how
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => /Still sending, you can go on/.test(document.getElementById('round-confirm-sub').textContent)", timeout=20000)
        assert page.locator("#round-submit-btn").is_disabled() and len(line.asked) >= 1
        assert page.evaluate("() => !document.body.children[0].inert")  # the page is free again
        page.locator("#round-cancel-btn").click()
        assert "Still sending, you can go on." in page.locator("#send-note").text_content()
        _press(page, 3, "words")  # after the press: another card, and words on one that is being sent
        _saved(page, 3)
        line.how = "good"
        page.wait_for_function("() => /Sent to session|Waiting for the agent/.test(document.getElementById('send-note').textContent)", timeout=30000)
        wait_sends(sends, 1)
        (sent,) = _rounds(directory)
        assert [a["comment_id"] for a in sent["answers"]] == ["question-1", "question-2"] and len(sent["receipt"]) == 2
        page.wait_for_function("() => document.getElementById('send-count').textContent === '1'")
        assert errors == []
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        _sent(page)
        wait_sends(sends, 2)
        assert [a["comment_id"] for a in _rounds(directory)[1]["answers"]] == ["question-3"]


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
        elif cut == "send":
            if how == "dead":  # it can still land: for half a minute the page only asks
                page.wait_for_function("() => /Checking whether your Send arrived/.test(document.getElementById('send-note').textContent)")
            page.wait_for_function("how => how === 'lost' ? /Your Send arrived \\(2\\)/.test(document.getElementById('send-note').textContent)"
                                   " : /The Send did not go out/.test(document.getElementById('round-confirm-sub').textContent)", arg=how, timeout=45000)
        else:
            page.wait_for_function("() => /The Send did not go out. Press Send again/.test(document.getElementById('round-confirm-sub').textContent)")
        asked = len([p for p in line.asked if p.startswith("rounds")])
        line.how = "good"
        if cut == "save":
            _saved(page, 2, 3)
            assert not _rounds(directory)
        else:
            page.wait_for_timeout(1500)
            assert len(_rounds(directory)) == (cut == "send" and how == "lost")  # never by itself
            assert len([p for p in line.asked if p.startswith("rounds")]) == asked
            if (cut, how) != ("send", "lost"):
                page.locator("#round-submit-btn").click()
            _sent(page)
            wait_sends(sends, 1)
            (sent,) = _rounds(directory)
            assert [a["comment_id"] for a in sent["answers"]] == ["question-2", "question-3"]
        for n, what in SERIES[1:3]:
            _once(directory, n, what)
        assert page.evaluate("() => Object.keys(localStorage).filter(k => /^annotate:(saves|send):/.test(k))") == []


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("how", ["lost", "dead"])
@pytest.mark.parametrize("what", ["reply", "note", "comment"])
def test_other_words_on_their_way_go_on_after_a_reload(tmp_path, monkeypatch, what, how, width):
    """A kept reply or note stopped with a script error after the reload: on a dead line nothing showed the words any more,
    and they were never asked again."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, _sends):
        base, line, errors = page.url.split("#")[0], Line(page.context), []
        page.on("pageerror", lambda e: errors.append(str(e)))
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "Which build?", "version": "v1"}]})
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "select", "text": "Ship now", "option_id": "now", "defer_push": True})

        def opened():
            page.reload()
            _open(page, width)
            page.evaluate("""() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded="false"]').forEach(b => b.click())""")
            card = page.locator("#comment-list [data-comment-id]", has_text="Which build?") if what == "reply" else _card(page, 1)
            if card.locator('[data-action="open-card"]').count():
                card.locator('[data-action="open-card"]').click()
            return card

        card = opened()
        line.how = how
        if what == "comment":
            page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
            page.frame_locator("#content-frame").locator('[data-anchor-id="s:checks"] h2').click(position={"x": 10, "y": 5})
            page.locator("#pop-ta").fill(WORDS)
            page.locator("#pop-save").click()
        else:
            card.locator("[data-reply-for]" if what == "reply" else "[data-decision-say-ta]").fill(WORDS)
            card.locator('[data-action="reply"]' if what == "reply" else '[data-note-action="add"]').first.click()
        line.wait(page, 1)
        opened()
        # Lost: the server has them, so they can stand there as saved. Dead: only this tab has them.
        page.wait_for_function("""([words, saving]) => { const t = document.getElementById('comment-list').innerText;
            return t.includes(words) && (!saving || t.includes('aving')); }""", arg=[WORDS, how == "dead"])
        line.how = "good"
        page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=30000)
        page.wait_for_function("() => !document.getElementById('comment-list').innerText.includes('aving')")
        assert str(_store(directory)).count(WORDS) == 1
        assert page.locator("#comment-list").inner_text().count(WORDS) == 1 and errors == []


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("then", ["arrives", "refused"])
def test_a_note_on_an_old_card_stays_in_sight_after_a_reload(tmp_path, width, then):
    """Earlier feedback is closed after the reload and the short list leaves the card out: it was read, but not shown."""
    directory = _directory(tmp_path)
    _long_history(directory, 120)
    store = json.loads((directory / "comments.json").read_text())
    old = next(c for area in ("anchors", "archived") for items in store[area].values() for c in items if c["id"] == "old-100")
    old["decision"] = {**old["decision"], "ts": "2026-09-01T10:00:00Z", "id": "d-old-100", "text": "Yes"}  # as every real one has
    old["replies"][0]["ts"] = "2026-09-01T10:00:00Z"
    (directory / "comments.json").write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, _base, _restart):
        line, errors = Line(page.context), []
        page.on("pageerror", lambda e: errors.append(str(e)))
        _open(page, 390)  # there an opened card does not move the document to its version
        page.locator('#comment-list [data-section-toggle="earlier"]').first.click()
        page.locator("#earlier-search").fill("Old question 100?")  # it stands on the third page of 50
        page.wait_for_function("() => document.querySelectorAll('#sec-body-earlier .citem').length === 1")
        card = page.locator('#comment-list [data-comment-id="old-100"]')
        card.locator('[data-action="open-card"]').click()
        card.locator("[data-decision-say-ta]").fill(WORDS)
        line.how = "dead"
        card.locator('[data-note-action="add"]').first.click()
        line.wait(page, 1)
        page.reload()
        _open(page, width)
        card.wait_for(state="attached")
        page.evaluate("() => document.querySelector('#comment-list [data-comment-id=\"old-100\"] [data-action=\"open-card\"]')?.click()")  # answered: folded
        page.wait_for_function("words => { const t = document.getElementById('comment-list').innerText; return t.includes(words) && t.includes('aving'); }", arg=WORDS)
        assert page.evaluate("() => AnnotateDocs.store().partial") is True  # the whole list was not read for it
        if then == "refused":
            page.context.route(POSTS, lambda route: route.fallback() if route.request.method == "GET" else
                               route.fulfill(status=409, content_type="application/json", body='{"error":"refused"}'))
            box = card.locator("[data-decision-say-ta]")
            box.wait_for(state="visible", timeout=20000)
            page.wait_for_function("words => [...document.querySelectorAll('#comment-list [data-decision-say-ta]')].some(t => t.value === words)", arg=WORDS, timeout=20000)
            assert "Not saved: refused." in card.inner_text()
        else:
            line.how = "good"
            page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=30000)
            page.wait_for_function("() => !document.getElementById('comment-list').innerText.includes('aving')")
            assert card.inner_text().count(WORDS) == 1
        assert (directory / "comments.json").read_text().count(WORDS) == (then == "arrives") and errors == []


def test_a_send_that_lands_after_the_page_gave_it_up_goes_once(tmp_path, monkeypatch):
    """The tab was loaded again while its request was still under way, and the request arrives after "did not go out"."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        line, held = Line(page.context, re.compile(r"/api/rounds/submit")), []
        page.context.on("request", lambda r: held.append(r) if "/api/rounds/submit" in r.url else None)
        _open(page, 1440)
        for n in (2, 3):
            _press(page, n, "both")
        _saved(page, 2, 3)
        line.how = "dead"
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        line.wait(page, 1)
        url, body = held[0].url, held[0].post_data
        page.reload()
        ready(page)
        page.wait_for_function("() => /The Send did not go out/.test(document.getElementById('round-confirm-sub').textContent)", timeout=45000)
        line.how = "good"
        assert page.evaluate("async ([url, body]) => (await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body })).status", [url, body]) == 200
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis') || /already been sent/.test(document.getElementById('round-confirm-sub').textContent)", timeout=20000)
        wait_sends(sends, 1)
        (sent,) = _rounds(directory)
        assert [a["comment_id"] for a in sent["answers"]] == ["question-2", "question-3"]
        page.wait_for_function("() => document.getElementById('send-count').textContent === '0'")
        for n in (2, 3):
            _once(directory, n, "both")


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("change", ["before-the-reply", "after-the-reply"])
@pytest.mark.parametrize("what", ["note", "words", "reply"])
def test_a_change_elsewhere_during_a_late_save_is_on_the_card_and_in_the_send_window(tmp_path, monkeypatch, what, change, width):
    """A late note left "Ship now" on the card while the server and the Send window had "Ship later"."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, _sends):
        base, held = page.url.split("#")[0], []
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "Which build?", "version": "v1"}]})
        if what != "words":
            _reviewer(base, "api/comments/question-1/decision", {"verdict": "select", "text": "Ship now", "option_id": "now", "defer_push": True})
        page.reload()
        _open(page, width)
        card = page.locator("#comment-list [data-comment-id]", has_text="Which build?") if what == "reply" else _card(page, 1)
        cid = card.get_attribute("data-comment-id")
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        page.route("**/api/comments/*/*", lambda route: held.append((route, route.fetch())), times=1)
        card.locator("[data-reply-for]" if what == "reply" else "[data-decision-say-ta]").fill(WORDS)
        card.locator('[data-action="reply"]' if what == "reply" else '[data-note-action="add"]').first.click()
        page.wait_for_timeout(500)

        def elsewhere():
            if what == "reply":
                _reviewer(base, f"api/comments/{cid}/reply", {"text": "From the other computer"})
            else:
                _reviewer(base, "api/comments/question-1/decision", {"verdict": "select", "text": "Ship later", "option_id": "later", "defer_push": True})

        def polls():
            for _ in range(3):
                page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
                page.wait_for_timeout(500)

        if change == "before-the-reply":
            elsewhere()
            polls()
        route, answer = held[0]
        route.fulfill(response=answer)
        page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))")
        page.wait_for_timeout(500)
        if change == "after-the-reply":
            elsewhere()
        polls()
        newest = "From the other computer" if what == "reply" else "Ship later"
        shown = """id => { const c = document.querySelector('#comment-list [data-comment-id="' + id + '"]');
            return c.querySelector('.answer-choice, .citem-line-txt')?.textContent || c.textContent; }"""
        text = page.evaluate(shown, cid)  # before Send is opened
        assert newest in text and "Ship now" not in text
        _open_send(page, width)
        page.wait_for_function("([id, t]) => document.querySelector('#sum-list [data-sum-id=\"' + id + '\"]')?.textContent.includes(t)", arg=[cid, newest])
        page.wait_for_timeout(500)
        window, text = page.locator(f'#sum-list [data-sum-id="{cid}"]').text_content(), page.evaluate(shown, cid)
        assert newest in window and newest in text and "Ship now" not in text, (window, text)
        stored = next(c for c in _store(directory) if c["id"] == cid)
        assert str(stored).count(WORDS) >= 1 and (what == "reply" or stored["decision"]["option_id"] == "later")


def _polls(page):
    for _ in range(3):
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(500)


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("change", ["edited", "deleted"])
@pytest.mark.parametrize("what", ["note", "note-alone", "reply"])
def test_a_late_reply_never_brings_back_words_edited_or_deleted_elsewhere(tmp_path, monkeypatch, what, change, width):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, _sends):
        base, held = page.url.split("#")[0], []
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "Which build?", "version": "v1"}]})
        if what != "reply":
            _reviewer(base, "api/comments/question-1/decision", {"verdict": "select", "text": "Ship now", "option_id": "now", "defer_push": True})
        if what == "note-alone":  # its answer went out: the note is all that waits
            _reviewer(base, "api/rounds/submit", {})
        page.reload()
        _open(page, width)
        card = page.locator("#comment-list [data-comment-id]", has_text="Which build?") if what == "reply" else _card(page, 1)
        cid = card.get_attribute("data-comment-id")
        card = page.locator(f'#comment-list [data-comment-id="{cid}"]')
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        page.route("**/api/comments/*/*", lambda route: held.append((route, route.fetch())), times=1)
        card.locator("[data-reply-for]" if what == "reply" else "[data-decision-say-ta]").fill(WORDS)
        card.locator('[data-action="reply"]' if what == "reply" else '[data-note-action="add"]').first.click()
        page.wait_for_timeout(500)
        _change(base, directory, cid, WORDS, "Other words" if change == "edited" else None)
        _polls(page)
        route, answer = held[0]
        route.fulfill(response=answer)
        page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))")
        _polls(page)
        there = page.evaluate("id => document.querySelector('#comment-list [data-comment-id=\"' + id + '\"]')?.textContent || ''", cid)
        assert WORDS not in there and ("Other words" in there) == (change == "edited"), there
        count = "1" if change == "edited" or what == "note" else "0"
        assert page.locator("#send-count").text_content() == count
        if count == "1":
            _open_send(page, width)
            window = page.locator("#sum-list").text_content()
            assert WORDS not in window and ("Other words" in window) == (change == "edited"), window
            assert page.locator("#send-count").text_content() == count


@pytest.mark.parametrize("how", ["desk", "phone", "ipad"])
@pytest.mark.parametrize("first", ["stays-as-it-is", "is-drawn-again", "is-drawn-again-with-a-box", "goes-away"])
def test_nothing_in_view_moves_when_a_card_above_it_is_taken_over(tmp_path, first, how):
    """One slow poll changes a card above the view, and in the other cases also the first one in view. He scrolls meanwhile."""
    directory = _page(tmp_path)
    with _session(tmp_path, directory, ipad=how == "ipad") as (page, base, _restart):
        for n in range(1, 13):
            if n == 2 and first == "goes-away":  # answered by a reply: without it the question is open again, in another section
                _reviewer(base, "api/comments/question-2/reply", {"text": "Brief"})
                continue
            _reviewer(base, f"api/comments/question-{n}/decision", {"verdict": "comment", "text": "In words. " * 9, "defer_push": True})
        page.set_viewport_size({"width": 390 if how == "phone" else page.viewport_size["width"], "height": 900 if first.endswith("a-box") else 620})  # the box is in view
        _reviewer(base, "api/comments/question-1/reply", {"text": "Short"})
        if first.startswith("is-drawn-again"):
            _reviewer(base, "api/comments/question-2/reply", {"text": "Brief"})
        page.reload(wait_until="networkidle")
        ready(page)
        feedback(page)
        for n in (1, 2):
            card = _card(page, n)
            if card.locator('[data-action="open-card"]').count():
                card.locator('[data-action="open-card"]').click()
        if first == "is-drawn-again-with-a-box":  # the box in view is held as well: together they correct once
            _card(page, 3).locator('[data-action="open-card"]').click()
            _card(page, 3).locator("[data-decision-say-ta]").fill(WORDS)
        held = "question-2" if first.startswith("is-drawn-again") else "question-3"
        tops = """id => { const body = document.getElementById('drawer-body');
            const doc = document.getElementById('content-frame').contentDocument, view = doc.scrollingElement;
            window.seen = window.seen || [...doc.querySelectorAll('p, h2, h3, li, button, textarea')].find(e => e.getClientRects().length && e.getBoundingClientRect().top > 60
                && !e.closest('[data-strip-item="question-1"], [data-comment-id="question-1"], [data-strip-item="question-2"], [data-comment-id="question-2"]'));
            return { rail: Math.round(body.querySelector('[data-comment-id="' + id + '"]').getBoundingClientRect().top - body.getBoundingClientRect().top), block: Math.round(seen.getBoundingClientRect().top),
                scrolled: Math.round(body.scrollTop) }; }"""
        page.evaluate("""() => { const card = document.querySelector('#comment-list [data-comment-id="question-2"]'), body = document.getElementById('drawer-body');
            body.scrollTop += card.getBoundingClientRect().top - body.getBoundingClientRect().top + 30;
            const view = document.getElementById('content-frame').contentDocument.scrollingElement; view.scrollTop = view.scrollHeight; }""")
        if first != "is-drawn-again-with-a-box":
            page.evaluate("() => document.activeElement.blur()")  # opening the card put the cursor in its box
        page.wait_for_timeout(400)
        if first == "is-drawn-again-with-a-box":
            held = "question-3"
        reads, start = [], page.evaluate(tops, held)["scrolled"]
        slow = [True]
        page.route("**/comments.json*", lambda route: reads.append(route) if slow[0] else route.continue_())
        long = "A much longer note than before. " * 30
        _change(base, directory, "question-1", "Short", long)
        if first != "stays-as-it-is":
            _change(base, directory, "question-2", "Brief", None if first == "goes-away" else long)
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        while not reads:
            page.wait_for_timeout(50)
        if how == "ipad":  # no wheel there
            page.evaluate("() => document.getElementById('drawer-body').scrollBy({ top: 24, behavior: 'instant' })")
        else:
            page.locator("#drawer-body").hover(position={"x": 40, "y": 200})
            page.mouse.wheel(0, 24)
        page.wait_for_timeout(500)
        before = page.evaluate(tops, held)
        assert abs(before["scrolled"] - start - 24) < 2, (start, before)
        assert "much longer" not in _card(page, 1).text_content()
        slow[0] = False
        for route in reads:
            route.continue_()
        _polls(page)
        assert "much longer" in _card(page, 1).text_content()
        assert ("much longer" in _card(page, 2).text_content()) == first.startswith("is-drawn-again")
        if first == "goes-away":
            assert page.evaluate("() => !AnnotateDocs.findComment('question-2').decision")
        after = page.evaluate(tops, held)
        assert abs(after["rail"] - before["rail"]) < 2, (before, after)
        # In the document a question that is open again needs more room for its choices: nothing holds the place there yet.
        assert first == "goes-away" or abs(after["block"] - before["block"]) < 2, (before, after)


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("on_it", ["words", "a-save", "open-choices"])
def test_a_card_in_use_does_not_follow_the_other_computer_until_it_is_free(tmp_path, monkeypatch, on_it, width):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, _sends):
        base = page.url.split("#")[0]
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "select", "text": "Ship now", "option_id": "now", "defer_push": True})
        page.reload()
        _open(page, width)
        card, line = _card(page, 1), Line(page.context)
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        box = card.locator("[data-decision-say-ta]")
        if on_it == "open-choices":
            card.locator('[data-decision-action="change"]').click()
        else:
            box.fill(WORDS)
        if on_it == "a-save":
            line.how = "dead"
            card.locator('[data-note-action="add"]').first.click()
            line.wait(page, 1)
        page.evaluate("() => document.activeElement.blur()")
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "select", "text": "Ship later", "option_id": "later", "defer_push": True})
        for _ in range(3):
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_timeout(500)
        answer = "() => AnnotateDocs.findComment('question-1').decision.option_id"
        assert page.evaluate(answer) == "now"
        if on_it == "words":
            assert box.input_value() == WORDS
            box.fill("")
            box.blur()
        elif on_it == "a-save":
            assert WORDS in card.text_content()
            line.how = "good"
            page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=30000)
        else:
            card.locator('[data-decision-action="cancel-change"]').click()
        for _ in range(3):
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_timeout(500)
        assert page.evaluate(answer) == "later"
        assert (directory / "comments.json").read_text().count(WORDS) >= (on_it == "a-save")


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


@pytest.mark.parametrize("place", ["list", "document"])
def test_refused_words_come_back_while_he_types_in_the_same_box(tmp_path, monkeypatch, place):
    """They go above what is in the box; no letter typed meanwhile is lost and the cursor stays where it was."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        _open(page, 1440)
        root = _card(page, 1) if place == "list" else page.frame_locator("#content-frame").locator('[data-strip-item="question-1"]')
        held = []
        page.route("**/api/comments/question-1/decision*", lambda route: held.append(route), times=1)
        box = root.locator('[data-decision-say-ta="question-1"]').first
        box.fill("First words")
        root.locator('[data-note-action="add"]' if place == "list" else '[data-decision-action="comment"]').first.click()
        if place == "list":
            _box(page, 1)
        else:
            root.locator('[data-decision-action="unfold"]').first.click()
        box.click()
        page.keyboard.type("Second end", delay=20)
        for _ in range(4):
            page.keyboard.press("ArrowLeft")
        page.keyboard.type(" words", delay=20)  # in the middle: "Second words| end"
        page.wait_for_timeout(200)
        assert held
        for i, letter in enumerate(" that go on and on"):
            if i == 6:
                held[0].fulfill(status=409, content_type="application/json", body='{"error":"refused"}')
            page.keyboard.type(letter)
            page.wait_for_timeout(40)
        assert box.input_value() == "First words\n\nSecond words that go on and on end"
        page.wait_for_timeout(700)  # past the next redraws
        page.keyboard.type("!")
        assert box.input_value() == "First words\n\nSecond words that go on and on! end"
        page.wait_for_timeout(700)
        assert page.evaluate("() => JSON.parse(localStorage.getItem('annotate:drafts:/:review') || '{}')['say:question-1']") == box.input_value()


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


CLOSED = {"withdrawn": "The agent withdrew this question meanwhile", "resolved": "The agent finished this card meanwhile",
          "addressed": "The agent finished this card meanwhile", "aside": "It was set aside for later somewhere else"}


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("since", ["answered", "discarded", "published", *CLOSED])
@pytest.mark.parametrize("how", ["lost", "dead"])
def test_a_save_asked_again_in_the_open_tab_never_undoes_what_was_done_since(tmp_path, monkeypatch, width, since, how):
    """Review 29A. "lost": the server had the save before the other screen acted; "dead": it had not."""
    if (width == 390 and since not in ("answered", "discarded", "resolved")) or how == "lost" and since in ("withdrawn", "aside"):
        pytest.skip("the same on both; an answered question is not withdrawn or set aside")
    what = "both" if width == 1440 else "choice"
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base, line = page.url.split("#")[0], Line(page.context)
        _open(page, width)
        line.how = how
        _press(page, 2, what)
        _is_answered(page, 2)
        line.wait(page, 1)
        other = page.context.browser.new_context().new_page()
        other.goto(base)
        _open(other, 1440)
        if since in ("answered", "discarded"):
            if how == "lost":
                _box(other, 2)  # opens the answered card
                _card(other, 2).locator('[data-decision-action="change"]').first.click()
            _card(other, 2).locator('[data-decision-action="custom"][data-option-id="later"]').first.click()
            _saved(other, 2)
        if since == "discarded":
            other.wait_for_timeout(500)
            assert other.evaluate("() => window.AnnotateDocs.discardPage()")["count"] == 1
        if since == "withdrawn":
            _agent(base, "api/comments/question-2", {"decision_request": None, "withdraw_reason": "settled"}, "PUT")
        if since == "published":
            _publish(tmp_path, directory, base, "v2")
        if since == "resolved":
            _publish(tmp_path, directory, base, "v2", numbers={1, 3, 4, 5})
            _agent(base, "api/comments/question-2", {"status": "resolved_in_version", "resolved_in_version": "v2",
                                                     "resolution_anchor_id": "s:checks"}, "PUT")
        if since == "addressed":
            _agent(base, "api/comments/question-2", {"status": "addressed_by_agent", "response_text": "Done."}, "PUT")
        if since == "aside":
            _card(other, 2).locator('[data-decision-action="later"]').first.click()
            other.wait_for_timeout(500)
        before = [c for c in _store(directory) if c["number"] == 2]
        line.how = "good"
        page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=20000)
        page.wait_for_timeout(1000)
        after = [c for c in _store(directory) if c["number"] == 2]
        if since != "published" or how == "lost":
            assert after == before  # not a byte changed
        if since in ("answered", "discarded"):
            assert (after[0]["decision"]["option_id"], bool(after[0]["decision"].get("discarded"))) == ("later", since == "discarded")
        elif since == "published" or how == "lost":
            assert sum("Ship now" in str((c.get("decision") or {}).get("text")) for c in after) == 1  # the answer is there, once
        else:  # the card stays as it was closed; what was pressed is in its box, and goes when Send is pressed
            text = "Ship now" + (f"\n\n2. {WORDS}" if what == "both" else "")
            _box(page, 2).wait_for(state="visible")
            assert _box(page, 2).input_value() == text
            assert f"{CLOSED[since]}. Your answer was not saved." in _card(page, 2).inner_text()
            _open_send(page, width)
            page.locator("#round-submit-btn").click()
            _sent(page)
            wait_sends(sends, 1)
            assert str(_rounds(directory)).count("Ship now") and str(_store(directory)).count("Ship now") >= 1
            assert _box_empty(page, 2)
        if how == "dead" and since in ("answered", "discarded"):
            text = _card(page, 2).inner_text()
            assert "Your choice was: Ship now." in text
            assert ("discarded" if since == "discarded" else "answered somewhere else since") in text and "Not saved" in text, text
            assert page.evaluate("() => JSON.parse(localStorage.getItem('annotate:drafts:/:review') || '{}')['say:question-2'] || ''") == (f"2. {WORDS}" if what == "both" else "")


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


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_another_tab_never_goes_on_with_a_send(tmp_path, monkeypatch, width):
    """Review 29A: words typed in a second tab after the press went out when a third one was opened."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (first, directory, _, sends):
        base, device = first.url.split("#")[0], first.context.browser.new_context()
        line, page, other = Line(device), device.new_page(), device.new_page()
        for tab in (page, other):
            tab.goto(base)
            _open(tab, width)
        line.how = "dead"
        _press(page, 1, "choice")
        _open_send(page, width)
        page.locator("#round-submit-btn").click()
        _box(other, 3).fill("Typed after the press")
        other.wait_for_timeout(500)
        third = device.new_page()
        third.goto(base)
        _open(third, width)
        third.wait_for_timeout(1500)
        assert third.locator("#round-confirm-backdrop.vis").count() == 0
        assert not [p for p in line.asked if p.startswith("rounds")]
        line.how = "good"
        _sent(page)
        wait_sends(sends, 1)
        third.wait_for_timeout(1500)
        (sent,) = _rounds(directory)
        assert [(a["comment_id"], a["text"]) for a in sent["answers"]] == [("question-1", "Ship now")]
        assert _box(other, 3).input_value() == "Typed after the press"


def test_what_is_answered_elsewhere_after_the_press_waits_for_the_next_send(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base, line = page.url.split("#")[0], Line(page.context)
        _open(page, 1440)
        line.how = "dead"
        _press(page, 1, "both")
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_timeout(1500)
        other = page.context.browser.new_context().new_page()
        other.goto(base)
        _open(other, 1440)
        _press(other, 2, "words")
        _saved(other, 2)
        line.how = "good"
        _sent(page)
        wait_sends(sends, 1)
        (sent,) = _rounds(directory)
        assert [a["comment_id"] for a in sent["answers"]] == ["question-1"]
        assert next(c for c in _store(directory) if c["id"] == "question-2")["decision"]["round_pending"]


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_nothing_done_after_the_press_goes_with_that_send(tmp_path, monkeypatch, width):
    """Review 29A: the page is free after ten seconds; a Library approval given then went out with the Send still on its way.
    Every other kind: test_a_send_takes_no_kind_written_after_its_press (server)."""
    directory = _page(tmp_path)
    save_copy(directory, {"schema_version": 1, "blocks": [{"id": "hero", "title": "Hero", "current": "r1", "status": "needs_you", "revisions": [
        {"id": "r1", "created_at": "2026-10-02T00:00:00+00:00", "author": {"id": "agent:builder"}, "status": "draft", "delta": {"ops": [{"insert": "Headline\n"}]}}]}]})
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (first, directory, _, sends):
        base, device = first.url.split("#")[0], first.context.browser.new_context()
        line, page = Line(device, re.compile(r"/api/rounds/submit")), device.new_page()
        page.goto(base)
        _open(page, width)
        _press(page, 1, "choice")
        _saved(page, 1)
        line.how = "dead"
        _open_send(page, width)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => /you can go on/.test(document.getElementById('round-confirm-sub').textContent)", timeout=20000)
        page.locator("#round-cancel-btn").click()
        feedback(page)
        _press(page, 3, "words")
        page.evaluate("() => window.AA.go({ view: 'library', item: 'hero' })")
        page.locator("#sp-approve-btn").wait_for(state="attached")
        page.locator("#sp-approve-btn").evaluate("b => b.click()")
        page.wait_for_function("async () => (await (await fetch('./api/copy')).json()).blocks[0].revisions.some(r => r.round_pending)")
        tab, computer = device.new_page(), first
        for n, other in ((4, tab), (5, computer)):
            other.goto(base + "#view=review")
            _open(other, 1440)
            _press(other, n, "choice")
            _saved(other, n)
        line.how = "good"
        page.wait_for_function("() => /Sent to session|Waiting for the agent/.test(document.getElementById('send-note').textContent)", timeout=30000)
        wait_sends(sends, 1)
        (sent,) = _rounds(directory)
        assert [a["comment_id"] for a in sent["answers"]] == ["question-1"] and sent["edits"] == [] and len(sent["receipt"]) == 1
        _open_send(page, width)
        page.locator("#round-submit-btn").click()
        _sent(page)
        wait_sends(sends, 2)
        rest = _rounds(directory)[1]
        assert [a["comment_id"] for a in rest["answers"]] == ["question-3", "question-4", "question-5"] and [e["status"] for e in rest["edits"]] == ["approved"]


@pytest.fixture(scope="module")
def release_2437(tmp_path_factory):
    """The real code of 2.43.7, which knows nothing of repeats."""
    at, root = tmp_path_factory.mktemp("release"), Path(__file__).parents[2]
    if subprocess.run(["git", "-C", str(root), "archive", "-o", str(at / "src.tar"), "bd4bd048", "src"], capture_output=True).returncode:
        pytest.skip("this checkout has no history")
    with tarfile.open(at / "src.tar") as tar:
        tar.extractall(at, filter="data")
    return at / "src"


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("how", ["lost", "dead"])
@pytest.mark.parametrize("what", ["answer", "comment", "send"])
def test_nothing_is_repeated_to_an_older_server(tmp_path, monkeypatch, release_2437, what, how, width):
    """Review 29A: 2.43.7 is put back while the tab is open. A repeat made a second comment there; later a save hung for ever,
    as that server says 404 in plain text."""
    directory = _page(tmp_path)
    with _session(tmp_path, directory) as (page, base, restart):
        monkeypatch.setenv("PYTHONPATH", str(release_2437))
        restart()
        assert page.request.get(base + "api/saved?id=x").status == 404
        line = Line(page.context, re.compile(r"/api/rounds/submit") if what == "send" else POSTS)
        _open(page, width)
        if what == "send":
            _press(page, 2, "both")
            _saved(page, 2)
        line.how = how
        if what == "answer":
            _press(page, 2, "both")
        elif what == "comment":
            page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
            page.frame_locator("#content-frame").locator('[data-anchor-id="s:checks"] h2').click(position={"x": 10, "y": 5})
            page.locator("#pop-ta").fill(WORDS)
            page.locator("#pop-save").click()
        else:
            _open_send(page, width)
            page.locator("#round-submit-btn").click()
            page.wait_for_function("() => /Not known whether this Send arrived/.test(document.getElementById('round-confirm-sub').textContent)", timeout=20000)
        page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=20000)
        page.wait_for_timeout(1000)
        assert len(line.asked) == 1, line.asked
        mine = str(_store(directory)).count(WORDS)
        if what == "send":
            assert len(_rounds(directory)) == (how == "lost")
        elif how == "lost":
            assert mine and "Not saved" not in page.locator("body").inner_text()
        elif what == "answer":
            assert not mine and _box(page, 2).input_value() == f"2. {WORDS}"
        else:
            assert not mine and page.locator("#pop-ta").input_value() == WORDS
            line.how = "good"
            page.locator("#pop-save").click()
            page.wait_for_function("words => window.AnnotateDocs.comments().some(c => c.text === words && !c.pending)", arg=WORDS)
        # The page works on with that server: one press, one round, everything in it once.
        line.how = "good"
        if what != "send":
            _open_send(page, width)
        if (what, how) != ("send", "lost"):
            page.locator("#round-submit-btn").click()
            _sent(page)
        (sent,) = _rounds(directory)
        assert str(sent["answers"]).count(WORDS) == 1 and len(sent["answers"]) == 1, sent["answers"]
