"""vi0u: a page drawn card by card, through a mixed series of steps here and on another computer, is the same as one opened
fresh: every section with its count, every card in its order with its words, the numbers, and the rows of the Send window."""

import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_page_budget import _long_history
from test_send_small_fix import _agent, _page, _reviewer

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

# Every section open from the start: opening one draws the whole list again and would hide a card drawn wrong.
SECTIONS = json.dumps(dict.fromkeys(["needs", "later", "ready", "waiting", "done", "earlier", "archived"], True))
# The older cards are drawn when they are near the screen (#40128).
LOADED = """() => { document.getElementById('sec-body-earlier')?.scrollIntoView();
  return !document.querySelector('#comment-list .earlier-block[data-block], #comment-list .earlier-tail [role=status]') && document.querySelector('#sec-body-earlier .citem'); }"""
# Its text, also off screen, without the key hints of the card he is on.
WORDS = """e => { const c = e.cloneNode(true); c.querySelectorAll('kbd').forEach(k => k.remove()); return c.textContent.replace(/\\s+/g, ' ').trim(); }"""
LIST = """() => { const words = """ + WORDS + """;
  const cards = [...document.querySelectorAll('#comment-list .citem')];
  return {
    sections: [...document.querySelectorAll('#comment-list > [data-section]')].map(s => [s.dataset.section, s.querySelector('.sec-hdr .badge').textContent,
      [...s.querySelectorAll('.citem')].map(c => c.dataset.commentId)]),
    cards: Object.fromEntries(cards.map(c => [c.dataset.commentId, [c.classList.contains('is-line'), words(c), [...c.querySelectorAll('textarea')].map(t => t.value)]])),
    numbers: ['tab-feedback-n', 'send-count', 'hdr-progress-txt', 'round-pending-n', 'round-bar-main'].map(id => document.getElementById(id).textContent),
  }; }"""
WINDOW = """() => [document.getElementById('sum-send-n').textContent, document.getElementById('round-confirm-sub').textContent, document.getElementById('round-discard-btn').disabled,
  [...document.querySelectorAll('#sum-list [data-sum-id], #sum-list .sum-group, #sum-list .sum-warn')].map(r => [r.dataset.sumId || '', r.innerText.replace(/\\s+/g, ' ').trim()])]"""


# Findings or the Library on the screen: its list, its rail by section, the numbers.
TAB = """view => { const words = """ + WORDS + """;
  return {
    rail: [...document.querySelectorAll('#rail-' + view + ' [data-section]')].map(s => [s.dataset.section, words(s)]),
    list: words(document.getElementById(view === 'findings' ? 'find-register' : 'sp-list-body')),
    numbers: ['tab-feedback-n', 'send-count', 'round-pending-n', 'round-bar-main', 'round-bar-sub'].map(id => document.getElementById(id).textContent),
  }; }"""


def _card(page, card):
    return page.evaluate("id => { const c = document.querySelector('#comment-list [data-comment-id=\"' + id + '\"]'); return [(" + WORDS + ")(c), [...c.querySelectorAll('textarea')].map(t => t.value)]; }", card)


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_a_page_drawn_step_by_step_is_like_one_opened_fresh(tmp_path, monkeypatch, width):
    def with_history(path):
        directory = _page(path)
        _long_history(directory, 40)  # one page of Earlier feedback
        store = json.loads((directory / "comments.json").read_text())
        for i in range(40):
            store["archived" if i % 2 else "anchors"][f"s:old{i}"][0]["number"] = 1000 + i
        (directory / "comments.json").write_text(json.dumps(store))
        return directory
    monkeypatch.setattr(rows, "_page", with_history)
    with rows._computers(tmp_path, monkeypatch, width) as (computer, _directory, base, _sends):
        def opened():
            page = computer()
            page.evaluate("s => localStorage.setItem('annotate:sections', s)", SECTIONS)
            page.reload(wait_until="networkidle")
            ready(page)
            feedback(page)
            page.locator('#comment-list [data-section-toggle="earlier"]').click()
            page.wait_for_function(LOADED)
            return page

        def answer(n, verdict="comment", text="Said elsewhere"):
            _reviewer(base, f"api/comments/question-{n}/decision", {"verdict": verdict, "text": text, "defer_push": True})

        def note(card, text="Noted elsewhere"):
            _reviewer(base, f"api/comments/{card}/reply", {"text": text})

        def submit():
            _reviewer(base, "api/rounds/submit", {})

        page = opened()

        def here(n, action):
            page.locator(f'#comment-list [data-comment-id="question-{n}"] {action}').first.click()
            page.wait_for_timeout(700)

        steps = [
            ("answered here", lambda: rows._add(page, "question-1", "Said here")),
            ("set aside here", lambda: here(4, '[data-decision-action="later"]')),
            ("both kinds sent elsewhere", lambda: (answer(2), answer(3, "accept", ""), submit())),
            ("another one answered here", lambda: rows._add(page, "question-10", "Said here too")),
            ("the window opens", lambda: rows._open(page, width)),
            ("two answers elsewhere", lambda: (answer(5), answer(6, "accept", ""))),
            ("one that was set aside is answered", lambda: answer(4)),
            ("a note on a sent one and on an old one", lambda: (note("question-2"), note("old-0"))),
            ("the card listed for its note is answered anew", lambda: answer(2, text="Said anew")),
            ("all of it discarded", lambda: _reviewer(base, "api/rounds/discard", {})),
            ("one answered again, another anew", lambda: (answer(5, text="Said again"), answer(9))),
            ("another answered elsewhere, the first ones wait", lambda: answer(12)),
            ("withdrawn by the agent", lambda: _agent(base, "api/comments/question-7", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")),
            ("all sent", submit),
            ("answered and sent elsewhere at once", lambda: (answer(11), submit())),
            ("a note on a sent one, and an answer", lambda: (note("question-5"), answer(14))),
        ]
        wrong = []
        for name, step in steps:
            step()
            rows._polls(page, 2)
            page.wait_for_function(LOADED)
            fresh = opened()
            mine, new = page.evaluate(LIST), fresh.evaluate(LIST)
            for part in ("sections", "numbers"):
                if mine[part] != new[part]:
                    wrong.append(f"{name}: {part}\n  step by step {mine[part]}\n  fresh        {new[part]}")
            for card in mine["cards"].keys() & new["cards"].keys():
                a, b = mine["cards"][card], new["cards"][card]
                if a[0] != b[0]:  # an answered card is one line until opened; the one he worked on is open
                    (page if a[0] else fresh).evaluate("id => document.querySelector('#comment-list [data-comment-id=\"' + id + '\"] [data-action=\"open-card\"]').click()", card)
                    a, b = [None, *_card(page, card)], [None, *_card(fresh, card)]
                if a[1:] != b[1:]:
                    wrong.append(f"{name}: {card}\n  step by step {a[1:]}\n  fresh        {b[1:]}")
            if page.evaluate("() => AA.send.isOpen()"):
                fresh.evaluate("() => AA.send.open()")  # its button is off when there is nothing to send
                fresh.wait_for_timeout(1000)
                a, b = page.evaluate(WINDOW), fresh.evaluate(WINDOW)
                if a != b:
                    wrong.append(f"{name}: the Send window\n  step by step {a}\n  fresh        {b}")
            fresh.context.close()
        assert not wrong, f"{len(wrong)}\n" + "\n".join(wrong[:12])


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("view", ["findings", "library"])
def test_findings_and_the_library_step_by_step_are_like_opened_fresh(tmp_path, monkeypatch, view, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)

        def opened(card):
            page = computer()
            rows._shelf(page, view, card)
            page.wait_for_timeout(500)
            return page

        def answer(card, text="Do it"):
            _reviewer(base, f"api/comments/{card}/decision", {"verdict": "select", "text": text, "defer_push": True})

        def note(card):
            _reviewer(base, f"api/comments/{card}/reply", {"text": "Noted elsewhere"})

        def submit():
            _reviewer(base, "api/rounds/submit", {})

        chosen, other = ("findings-1", "findings-2") if view == "findings" else ("library-1", "library-1")
        page = opened(6)

        def here():
            page.locator(f"#rail-{view} [data-{'opt' if view == 'findings' else 'q-opt'}=yes]").first.evaluate("b => b.click()")
            page.wait_for_function("id => { const d = AnnotateDocs.findComment(id).decision; return d && !d.pending; }", arg="findings-6" if view == "findings" else chosen)

        steps = [
            ("answered here", 6, here),
            ("another one chosen", 1, lambda: rows._shelf(page, view, 1)),
            ("one sent elsewhere, with the one from here", 1, lambda: (answer(other), submit())),
            ("the one chosen, sent elsewhere", 1, lambda: (answer(chosen), submit())),
            ("the window opens", 1, lambda: page.evaluate("() => AA.send.open()")),
            ("a question of the review answered elsewhere", 1, lambda: answer("question-1", "Ship now")),
            ("the one chosen answered anew, not sent", 1, lambda: answer(chosen, "Leave it")),
            ("a note on it", 1, lambda: note(chosen)),
            ("the one chosen answered anew and sent", 1, lambda: (answer(chosen, "Leave it"), submit())),
            ("another question of the review answered", 1, lambda: answer("question-2", "Ship now")),
            ("a note on it and on a sent one", 1, lambda: (note("question-2"), note("question-1"))),
            ("all of it discarded", 1, lambda: _reviewer(base, "api/rounds/discard", {})),
            ("two more answered elsewhere", 1, lambda: (answer("question-3", "Ship later"), answer("question-4", "Ship now"))),
            ("withdrawn by the agent", 1, lambda: [_agent(base, f"api/comments/{card}", {"decision_request": None, "withdraw_reason": "Settled"}, method="PUT")
                                                   for card in ("findings-5", "question-7")]),
            ("all sent", 1, submit),
            ("the one chosen changed once more and sent", 1, lambda: (answer(chosen), submit())),
        ]
        wrong = []
        for name, card, step in steps:
            step()
            rows._polls(page, 2)
            fresh = opened(card)
            mine, new = page.evaluate(TAB, view), fresh.evaluate(TAB, view)
            wrong += [f"{name}: {part}\n  step by step {mine[part]}\n  fresh        {new[part]}" for part in mine if mine[part] != new[part]]
            if page.evaluate("() => AA.send.isOpen()"):
                fresh.evaluate("() => AA.send.open()")
                fresh.wait_for_timeout(1000)
                a, b = page.evaluate(WINDOW), fresh.evaluate(WINDOW)
                if a != b:
                    wrong.append(f"{name}: the Send window\n  step by step {a}\n  fresh        {b}")
            fresh.context.close()
        assert not wrong, f"{len(wrong)}\n" + "\n".join(wrong[:12])
