"""#40118: the open Send window lists what its number counts, also when another computer sends or saves meanwhile."""

import json
import urllib.request
from contextlib import contextmanager
from urllib.parse import quote

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import _open_send, _page, _poll, _press_send, _publish, _reviewer, _store

from agent_annotate.categories import save_findings_sets
from agent_annotate.copy_state import save_copy

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])


@contextmanager
def _computers(tmp_path, monkeypatch, width):
    """(open a page on a computer of its own, the page's directory, its address, the sends)."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (first, directory, _, sends):
        base = first.url.split("#")[0]
        first.goto("about:blank")
        opened = []

        def computer():
            opened.append(first.context.browser.new_context(viewport={"width": width, "height": 960}))
            page = opened[-1].new_page()
            page.set_default_timeout(15000)
            page.goto(base, wait_until="networkidle")
            ready(page)
            feedback(page)
            return page
        yield computer, directory, base, sends
        for context in opened:
            context.close()


def _shelves(directory):
    """Six open findings, `findings-1` to `findings-6`, and six Library items with their one open question, `library-1`."""
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    ask = dict(store["anchors"]["d:q1"][0])
    ask["decision_request"] = {"prompt": "Do it?", "options": [{"id": "yes", "label": "Do it"}, {"id": "no", "label": "Leave it"}],
                               "requested_at": ask["created_at"]}
    for n in range(1, 7):
        store["anchors"][f"finding:{n}"] = [dict(ask, id=f"findings-{n}", number=200 + n, category="findings", anchor_id=f"finding:{n}",
                                                 finding={"set": "design", "title": f"Finding {n}"})]
    store["anchors"]["copy:item1"] = [dict(ask, id="library-1", number=301, category="library", anchor_id="copy:item1")]
    path.write_text(json.dumps(store))
    save_findings_sets(directory, [{"id": "design", "label": "Design audit"}])
    save_copy(directory, {"groups": [{"id": "copy", "label": "Copy"}], "blocks": [
        {"id": f"item{n}", "title": f"Item {n}", "where": f"Item {n}", "group": "copy", "question_comment_id": "library-1", "current": "r1",
         "revisions": [{"id": "r1", "created_at": "2026-10-01T10:00:00Z", "author": {"id": "agent:copy"}, "status": "draft",
                        "delta": {"ops": [{"insert": "Copy.\n"}]}}]} for n in range(1, 7)]})


def _shelf(page, view, n=1):
    """The Findings or the Library tab with finding or item `n` chosen."""
    page.evaluate("to => window.AA.go(to)", {"view": view, "f": f"findings-{n}"} if view == "findings" else {"view": view, "item": f"item{n}"})
    page.locator(f'#rail-findings [data-card="findings-{n}"]' if view == "findings" else '#rail-library [data-q="library-1"]').first.wait_for(state="attached")


def _box(page, card_id):
    page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
    card = page.locator(f'#comment-list [data-comment-id="{card_id}"]')
    if card.locator('[data-action="open-card"]').count():
        card.locator('[data-action="open-card"]').click()
    return card.locator(f'[data-decision-say-ta="{card_id}"]').first


def _add(page, card_id, text):
    """Words typed and saved: the first are the answer, later ones a note."""
    _box(page, card_id).click()
    page.keyboard.type(text, delay=2)
    page.locator(f'#comment-list [data-comment-id="{card_id}"] [data-note-action="add"]').click()
    page.wait_for_function("id => { const d = window.AnnotateDocs.findComment(id).decision; return d && !d.pending; }", arg=card_id)
    page.wait_for_timeout(500)


def _polls(page, times=2):
    for _ in range(times):
        _poll(page)
        page.wait_for_timeout(700)


def _shows(page, n, at="#send-count"):
    """Exactly this number, at the latest 5 s after a Send, a save or a poll: it may need the read that follows."""
    playwright.expect(page.locator(at)).to_have_text(n, timeout=5000)


def _count(page):
    return page.locator("#send-count").text_content()


def _send(page, width, sends, count):
    assert _press_send(page, width) is None
    wait_sends(sends, count)
    page.wait_for_timeout(500)
    feedback(page)


def _window(page):
    """(the number on its button, its sentence, the cards listed as going, all its words)."""
    return page.evaluate("""() => { const rest = [...document.querySelectorAll('.sum-rest-hdr')];
        const goes = [...document.querySelectorAll('#sum-list [data-sum-id]')].filter(r => !rest.some(h => h.compareDocumentPosition(r) & 4));
        return [document.getElementById('sum-send-n').textContent, document.getElementById('round-confirm-sub').textContent,
          goes.map(r => r.dataset.sumId), document.getElementById('sum-list').innerText]; }""")


def _open(page, width):
    _open_send(page, width)
    page.wait_for_timeout(1000)


@WIDTHS
def test_the_open_window_follows_a_send_and_a_save_elsewhere(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, _base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        _add(a, "question-2", "No, too late")
        b = computer()
        _open(b, width)
        number, _, going, words = _window(b)
        assert (number, going) == ("2", ["question-1", "question-2"]) and "Yes, the green one" in words
        _send(a, width, sends, 1)
        _polls(b)
        _shows(b, "0", "#sum-send-n")
        number, says, going, _ = _window(b)
        assert (number, going) == ("0", []) and "Going to the agent" not in says
        # General feedback is being typed while the other computer saves an answer: it stays, with the cursor.
        b.locator("#sum-gf-ta").click()
        b.keyboard.type("While this is open", delay=10)
        _add(a, "question-3", "After the holiday")
        _polls(b, 1)
        b.keyboard.type(", more", delay=10)
        assert b.locator("#sum-gf-ta").input_value() == "While this is open, more"
        _shows(b, "2", "#sum-send-n")
        number, says, going, words = _window(b)
        assert (number, going) == ("2", ["question-3"]) and "After the holiday" in words and "general feedback" in says
        _shows(b, "2")
        assert _count(b) == "2"


@WIDTHS
def test_an_answer_being_changed_in_the_window_keeps_its_box(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, _base, _sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        b = computer()
        _open(b, width)
        b.locator('#sum-list [data-sum-edit="question-1"]').click()
        box = b.locator('#sum-list [data-decision-say-ta="question-1"]')
        box.click()
        b.keyboard.type("Half a sen", delay=10)
        _add(a, "question-3", "After the holiday")
        _polls(b, 1)
        b.keyboard.type("tence", delay=10)
        assert box.input_value() == "Half a sentence"
        _shows(b, "2", "#sum-send-n")
        number, _, going, _ = _window(b)
        assert (number, going) == ("2", ["question-1", "question-3"])


@WIDTHS
@pytest.mark.parametrize("typed", [False, True], ids=["nothing-typed", "words-typed"])
def test_the_row_being_changed_follows_a_send_elsewhere(tmp_path, monkeypatch, width, typed):
    with _computers(tmp_path, monkeypatch, width) as (computer, _directory, _base, sends):
        a = computer()
        _add(a, "question-1", "Yes, the green one")
        b = computer()
        _open(b, width)
        b.locator('#sum-list [data-sum-edit="question-1"]').click()
        box = b.locator('#sum-list [data-decision-say-ta="question-1"]')
        box.click()
        if typed:
            b.keyboard.type("Half a sen", delay=10)
        _send(a, width, sends, 1)
        _polls(b)
        _shows(b, "1" if typed else "0", "#sum-send-n")
        number, says, going, _ = _window(b)
        if typed:  # they go as a note now, and he can type on
            b.keyboard.type("tence", delay=10)
            assert box.input_value() == "Half a sentence"
            assert (number, going) == ("1", ["question-1"]) and "1 comment" in says
        else:
            assert (number, going) == ("0", []) and "Going to the agent" not in says
        _shows(b, number)
        assert _count(b) == number


def test_words_typed_in_a_row_move_it_when_the_cursor_has_left(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, _base, _sends):
        b = computer()
        _add(b, "question-1", "Yes, the green one")
        _open(b, 1440)
        b.locator("#sum-list .sum-rest-hdr").click()
        b.locator('#sum-list [data-sum-edit="question-3"]').click()
        box = b.locator('#sum-list [data-decision-say-ta="question-3"]')
        box.click()
        box.evaluate("ta => { ta.dataset.same = '1'; }")
        b.keyboard.type("After the holiday", delay=10)
        _polls(b, 1)
        assert box.get_attribute("data-same") == "1"  # never moved away under his hands
        b.locator("#sum-gf-ta").click()
        _polls(b, 1)
        _shows(b, "2", "#sum-send-n")
        number, _, going, _ = _window(b)
        assert (number, going) == ("2", ["question-1", "question-3"])


def test_general_feedback_keeps_the_cursor_when_the_window_is_drawn_again(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, _directory, _base, _sends):
        a, b = computer(), computer()
        b.evaluate("() => window.AA.go({ view: 'review', send: '1', sumedit: 'gf' })")  # Edit on its row in another document
        box = b.locator("#sum-gf-ta")
        playwright.expect(box).to_be_focused()
        b.keyboard.type("one two three", delay=10)
        for _ in range(5):
            b.keyboard.press("ArrowLeft")
        box.evaluate("ta => { ta.dataset.same = '1'; }")
        _add(a, "question-3", "After the holiday")
        _polls(b, 1)
        assert box.get_attribute("data-same") is None  # it was drawn again
        b.keyboard.type("and ", delay=10)
        assert box.input_value() == "one two and three"
        # The box takes the cursor only once: on the button it stays.
        b.locator("#round-submit-btn").focus()
        _add(a, "question-4", "Yes")
        _polls(b, 1)
        playwright.expect(b.locator("#round-submit-btn")).to_be_focused()


@WIDTHS
def test_a_comment_deleted_elsewhere_with_this_window_open_is_not_listed_as_sent(tmp_path, monkeypatch, width):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, sends):
        for text in ("Keep this comment", "Delete this comment"):
            urllib.request.urlopen(urllib.request.Request(base + "api/comments", method="POST", headers={"Content-Type": "application/json"},
                                                          data=json.dumps({"anchor_id": "general:v1", "text": text}).encode())).close()
        deleted = next(c["id"] for c in _store(directory) if c.get("text") == "Delete this comment")
        a = computer()
        assert _count(a) == "2"
        _open(a, width)
        request = urllib.request.Request(base + "api/comments/" + deleted, method="DELETE")
        assert urllib.request.urlopen(request).status == 200
        a.locator("#round-submit-btn").click()
        wait_sends(sends, 1)
        a.wait_for_function("() => /already been/.test(document.getElementById('round-confirm-sub').textContent)")
        last = json.loads((directory / "rounds.ndjson").read_text().splitlines()[-1])
        assert [line["answer"] for line in last["receipt"]] == ["Keep this comment"] == [x["text"] for x in last["answers"]]
        assert a.locator("#round-confirm-sub").text_content() == "1 sent. #16 had already been sent, discarded or deleted."
        assert a.locator("#round-confirm-sub").is_visible() and "(1)" in a.locator("#send-note").text_content()


def test_an_accept_and_its_note_both_stand_in_history(tmp_path, monkeypatch):
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, sends):
        _reviewer(base, "api/comments/question-1/decision", {"verdict": "accept", "defer_push": True})
        a = computer()
        _add(a, "question-1", "Comment: only on weekdays")
        _send(a, 1440, sends, 1)
        last = json.loads((directory / "rounds.ndjson").read_text().splitlines()[-1])
        assert [(x["verdict"], x["notes"]) for x in last["answers"]] == [("accept", ["Comment: only on weekdays"])]
        assert [line["answer"] for line in last["receipt"]] == ["Accepted\n\nComment: only on weekdays"]
        shown = a.evaluate("() => window.AnnotateDocs.sentRounds()[0].items.map(i => i.answer)")
        assert shown == ["Accepted\n\nComment: only on weekdays"]


@pytest.mark.parametrize("older", ["a draft that is sent", "a note deleted elsewhere"])
def test_words_on_an_older_copy_are_never_called_gone_when_the_question_was_sent(tmp_path, monkeypatch, older):
    """Review 18. The draft goes to the newest copy and stands in that copy's line."""
    with _computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, sends):
        def answered(card_id):
            _reviewer(base, f"api/comments/{card_id}/decision", {"verdict": "accept", "defer_push": True})
            _reviewer(base, "api/rounds/submit", {})
        answered("question-1")
        a = computer()
        if older.startswith("a draft"):
            _box(a, "question-1").click()
            a.keyboard.type("Draft words", delay=5)
            a.wait_for_timeout(600)
        _publish(tmp_path, directory, base, "v2")
        newest = next(c["id"] for c in _store(directory) if c.get("number") == 1 and c["version"] == "v2")
        answered(newest)
        _reviewer(base, f"api/comments/{newest}/reply", {"text": "Saved note"})
        if not older.startswith("a draft"):
            _reviewer(base, "api/comments/question-1/reply", {"text": "Older note"})
        a.reload(wait_until="networkidle")
        ready(a)
        feedback(a)
        assert _count(a) == "2"
        wait_sends(sends, 2)
        _open(a, 1440)
        if not older.startswith("a draft"):
            replies = next(c for c in _store(directory) if c["id"] == "question-1")["replies"]
            at = next(i for i, r in enumerate(replies) if r["text"] == "Older note")
            urllib.request.urlopen(urllib.request.Request(
                f"{base}api/comments/question-1/replies/{at}?ts={quote(replies[at]['ts'])}", method="DELETE")).close()
        a.locator("#round-submit-btn").click()
        a.locator("#round-confirm-backdrop").wait_for(state="hidden")  # nothing is reported as gone or failed
        wait_sends(sends, 3)
        last = json.loads((directory / "rounds.ndjson").read_text().splitlines()[-1])
        assert [line["answer"] for line in last["receipt"]] == [x["text"] for x in last["answers"]] == [
            "Saved note\n\nDraft words" if older.startswith("a draft") else "Saved note"]
        assert "(1)" in a.locator("#send-note").text_content()  # as History: the draft and the note are one line of one question
        _shows(a, "0")
        assert _count(a) == "0"


@WIDTHS
@pytest.mark.parametrize("window", [True, False], ids=["window-open", "window-closed"])
@pytest.mark.parametrize("view", ["findings", "library"])
def test_a_tab_without_a_document_follows_what_is_sent_elsewhere(tmp_path, monkeypatch, width, view, window):
    with _computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _shelves(directory)
        page = computer()
        if window:
            _add(page, "question-1", "Said here")  # its button is off when there is nothing to send
        _shelf(page, view)
        place = "() => document.querySelector('#rail-" + view + " :is([data-card=\"findings-1\"], [data-q=\"library-1\"])').closest('[data-section]').dataset.section"
        assert page.evaluate(place) == "needs"
        if window:
            _open(page, width)
        _reviewer(base, f"api/comments/{view}-1/decision", {"verdict": "select", "text": "Do it", "defer_push": True})
        _reviewer(base, "api/rounds/submit", {})
        _polls(page)
        assert page.evaluate(place) != "needs"
        _reviewer(base, "api/comments/question-2/decision", {"verdict": "comment", "text": "Said elsewhere", "defer_push": True})
        _polls(page)
        assert page.evaluate(place) != "needs"
