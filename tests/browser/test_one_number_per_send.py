"""One Send, one number: the button, the Send window, the line beside Send and History say how many go out, before the press and from
the first moment after it (seen on 25 December: "Waiting for the agent (7)", and 11 with the next check; agent-annotate-ecsz)."""
import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME
from test_draft_document_keys import _type_gf
from test_other_plan import _go
from test_send_small_fix import _open_send, _reviewer, _rounds, _store

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
# Every number the line beside Send says, from now on.
WATCH = """() => { const seen = window.__said = []; const at = document.getElementById('send-note');
  new MutationObserver(() => { const n = /\\((\\d+)\\)/.exec(at.textContent); if (n && seen.at(-1) !== n[1]) seen.push(n[1]); }).observe(at, { childList: true, characterData: true, subtree: true }); }"""


def _plans(directory):
    """Two plans with one open question each, `alpha-1` and `beta-1`. The page opens with Alpha."""
    for plan in ("alpha", "beta"):
        publish_plan_revision(directory, plan, f"<h1>{plan}</h1><p>Plan.</p>", title=plan.title(), section="tracking" if plan == "alpha" else None)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    for plan in ("alpha", "beta"):
        store["anchors"][f"s:{plan}"] = [{
            "id": f"{plan}-1", "anchor_id": f"s:{plan}", "category": "plans", "doc": f"plan:{plan}", "author": "agent:old", "replies": [], "text": "A question.", "version": "v1",
            "status": "open", "created_at": "2026-09-02T00:00:00Z", "decision_request": {"prompt": f"Which {plan}?", "options": [{"id": "accept", "label": "Yes"}]}}]
    path.write_text(json.dumps(store))


def _say(base, card, text):
    _reviewer(base, f"api/comments/{card}/decision", {"verdict": "comment", "text": text, "defer_push": True})


def _send_it(page, directory, n):
    """The same number everywhere, and never another one beside Send."""
    page.evaluate(WATCH)
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.getElementById('round-confirm-backdrop').classList.contains('vis')")
    page.wait_for_timeout(6500)  # the line's own words are over: from here on it says what the server recorded
    rows._polls(page)
    assert page.evaluate("() => window.__said") == [n]
    last = _rounds(directory)[-1]
    assert len(last["receipt"]) == int(n)
    rows._shows(page, "0")
    page.evaluate("() => { AA.rail.setTab('history'); AA.rail.setFilter('all'); }")
    assert page.evaluate("() => AA.send.receipts()[0].items.length") == int(n)
    return last


@WIDTHS
@pytest.mark.parametrize("answered", ["before the page opened", "on another computer"])
def test_an_answer_on_a_plan_that_is_not_open_is_counted_and_shown(tmp_path, monkeypatch, width, answered):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _plans(directory)
        _say(base, "question-1", "Ship now")
        if answered == "before the page opened":
            _say(base, "alpha-1", "The first one")
        page = computer()
        _go(page, "plans", "beta")
        if answered == "on another computer":
            rows._shows(page, "1")
            _say(base, "alpha-1", "The first one")
            rows._polls(page)
        rows._shows(page, "2")
        _open_send(page, width)
        rows._shows(page, "2", "#sum-send-n")
        plans = page.locator('#sum-list [data-sum-tab="plans"]').inner_text()
        assert "Alpha" in plans and "Which alpha?" in plans and "The first one" in plans
        assert "1 on another plan" in page.locator("#round-confirm-sub").text_content()
        last = _send_it(page, directory, "2")
        assert [(x["cat"], x["answer"], x.get("doc")) for x in last["receipt"]] == [("review", "Ship now", None), ("plans", "The first one", "plan:alpha")]


@WIDTHS
def test_an_answer_on_a_question_the_library_no_longer_asks_is_counted_and_shown(tmp_path, monkeypatch, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        _say(base, "library-1", "Keep it short")
        path = directory / "copy.json"
        path.write_text(path.read_text().replace('"library-1"', '"library-2"'))
        page = computer()
        rows._shows(page, "1")
        _open_send(page, width)
        rows._shows(page, "1", "#sum-send-n")
        assert "Keep it short" in page.locator('#sum-list [data-sum-tab="library"]').inner_text()
        _send_it(page, directory, "1")


@WIDTHS
def test_the_result_counts_what_the_server_recorded(tmp_path, monkeypatch, width):
    """The reads before the Send fail, so the page cannot know of the edit made elsewhere just before the press. The server takes it."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        _say(base, "question-1", "Ship now")
        page = computer()
        _open_send(page, width)
        page.wait_for_timeout(2500)
        page.route("**/api/copy*", lambda route: route.abort())
        _reviewer(base, "api/copy/item1/proposal", {"delta": {"ops": [{"insert": "Better copy.\n"}]}, "base_revision": "r1", "request_id": "00000000-0000-4000-8000-000000000001"})
        page.wait_for_timeout(1100)  # a second later: before the press for certain
        rows._shows(page, "1", "#sum-send-n")
        _send_it(page, directory, "2")


def _kept(page):
    """The texts the open window names as not in this Send, each with its reason."""
    return page.evaluate("() => [...document.querySelectorAll('.kept-draft')].map(n => [n.querySelector('.kept-draft-say').textContent, n.querySelector('p').textContent])")


@WIDTHS
@pytest.mark.parametrize("answered", ["before the page opened", "on another computer"])
def test_discard_takes_what_the_window_shows_and_says_so(tmp_path, monkeypatch, width, answered):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        _plans(directory)
        page = None if answered.startswith("before") else computer()
        if page:
            _go(page, "plans", "beta")
        _say(base, "alpha-1", "The first one")
        _reviewer(base, "api/copy/item1/proposal", {"delta": {"ops": [{"insert": "Better copy.\n"}]}, "base_revision": "r1", "request_id": "00000000-0000-4000-8000-000000000001"})
        if page:
            rows._polls(page)
        else:
            page = computer()
            _go(page, "plans", "beta")
        _open_send(page, width)
        rows._shows(page, "2", "#sum-send-n")
        assert "The first one" in page.locator('#sum-list [data-sum-tab="plans"]').inner_text()
        page.locator("#round-discard-btn").click()  # it was off for an answer given elsewhere since the page opened
        playwright.expect(page.locator("#send-note")).to_have_text("Discarded 1 pending verdict and 1 Library change — nothing sent")
        rows._polls(page)
        rows._shows(page, "0")
        stored = next(c for c in _store(directory) if c["id"] == "alpha-1")
        assert stored["decision"]["text"] == "The first one" and stored["decision"]["discarded_at"] and not _rounds(directory)
        _go(page, "plans", "alpha")
        assert "Discarded, not sent: The first one" in page.locator('#comment-list [data-comment-id="alpha-1"]').inner_text()


@WIDTHS
def test_words_typed_on_a_plan_that_is_not_open_are_named_and_stay(tmp_path, monkeypatch, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _plans(directory)
        _say(base, "question-1", "Ship now")
        page = computer()
        _go(page, "plans", "alpha")
        rows._box(page, "alpha-1").click()
        page.keyboard.type("Typed on the question", delay=2)
        _type_gf(page, "Typed for all of Alpha")
        rows._shows(page, "3")
        _go(page, "plans", "beta")
        rows._shows(page, "1")
        _open_send(page, width)
        rows._shows(page, "1", "#sum-send-n")
        why = "Typed on the plan “Alpha”. Open that plan to send it."
        assert sorted(_kept(page)) == [[why, "Typed for all of Alpha"], [why, "Typed on the question"]]
        last = _send_it(page, directory, "1")
        assert [x["answer"] for x in last["receipt"]] == ["Ship now"]
        _go(page, "plans", "alpha")  # both still stand in their boxes, and go from here
        rows._shows(page, "2")
        assert rows._box(page, "alpha-1").input_value() == "Typed on the question" and page.locator("#gf-ta").input_value() == "Typed for all of Alpha"
        _open_send(page, width)
        assert _kept(page) == []


@WIDTHS
def test_an_answer_on_the_only_plan_goes_with_its_line_when_that_plan_is_hidden(tmp_path, monkeypatch, width):
    """Review 39: answered by a link; opened normally, no plan is open."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _plans(directory)
        for plan in ("alpha", "beta"):
            publish_plan_revision(directory, plan, f"<h1>{plan}</h1><p>Plan.</p>", title=plan.title(), section="hidden")
        page = computer()
        _go(page, "plans", "alpha")
        rows._box(page, "alpha-1").click()
        page.keyboard.type("Typed and saved", delay=2)
        page.locator('#comment-list [data-comment-id="alpha-1"] [data-note-action="add"], #comment-list [data-comment-id="alpha-1"] [data-decision-action="comment"]').first.click()
        page.wait_for_function("() => { const d = AnnotateDocs.findComment('alpha-1').decision; return d && !d.pending; }")
        _type_gf(page, "Typed, not saved")
        page.goto(base + "?again", wait_until="networkidle")
        rows.ready(page)
        assert page.evaluate("() => AnnotateDocs.planId()") is None
        rows._shows(page, "1")
        _open_send(page, width)
        rows._shows(page, "1", "#sum-send-n")
        plans = page.locator('#sum-list [data-sum-tab="plans"]').inner_text()
        assert "Which alpha?" in plans and "Typed and saved" in plans and "Nothing to send yet" not in plans
        assert _kept(page) == [["Typed on the plan “Alpha”. Open that plan to send it.", "Typed, not saved"]]
        last = _send_it(page, directory, "1")
        assert [x["answer"] for x in last["receipt"]] == ["Typed and saved"]


def test_a_second_reviewers_note_makes_no_send_of_the_first(tmp_path, monkeypatch):
    """Review 39: their note on his sent comment, on a plan that is not open. Only their own Send takes it."""
    with rows._computers(tmp_path, monkeypatch, 1440) as (computer, directory, base, _sends):
        _plans(directory)
        _say(base, "alpha-1", "The first one")
        _reviewer(base, "api/rounds/submit", {})
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        store["anchors"]["s:mine"] = [{"id": "mine", "anchor_id": "s:mine", "category": "plans", "doc": "plan:alpha", "author": store["anchors"]["s:alpha"][0]["decision"]["by"],
                                       "text": "Went long ago", "version": "v1", "status": "open", "created_at": "2026-09-02T00:00:00Z", "flagged_for_session": True, "flagged_at": "2026-09-03T00:00:00Z",
                                       "replies": [{"author": "second@example.com", "text": "Theirs", "ts": "2026-09-04T00:00:00Z", "sent_at": None}]}]
        path.write_text(json.dumps(store))
        page = computer()
        _go(page, "plans", "beta")
        rows._polls(page)
        rows._shows(page, "0")


@WIDTHS
def test_a_comment_on_the_anchor_of_two_findings_goes_as_one_line(tmp_path, monkeypatch, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        path = directory / "comments.json"
        store = json.loads(path.read_text())
        moved = store["anchors"].pop("finding:2")
        store["anchors"]["finding:1"] += [dict(c, anchor_id="finding:1") for c in moved]
        path.write_text(json.dumps(store))
        _reviewer(base, "api/comments", {"anchor_id": "finding:1", "text": "About both of them", "category": "findings"})
        page = computer()
        for n in (1, 2):  # to be read under each of the two
            rows._shelf(page, "findings", n)
            playwright.expect(page.locator("#rail-findings")).to_contain_text("About both of them")
        rows._shows(page, "1")
        _open_send(page, width)
        rows._shows(page, "1", "#sum-send-n")
        assert page.locator("#sum-list").inner_text().count("About both of them") == 1
        _send_it(page, directory, "1")


BLOCKED = "for (const s of ['localStorage', 'sessionStorage']) Object.defineProperty(window, s, { get() { throw new DOMException('blocked', 'SecurityError'); } });"


@WIDTHS
def test_the_send_window_opens_and_sends_with_the_storage_blocked(tmp_path, monkeypatch, width):
    """Review 39, second look: with the browser's storage blocked, no press opened the window any more."""
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _plans(directory)
        _say(base, "alpha-1", "The first one")
        page = computer()
        page.context.add_init_script(BLOCKED)
        page.goto(base + "?blocked", wait_until="networkidle")
        rows.ready(page)
        rows.feedback(page)
        assert page.evaluate("() => { try { return !!localStorage; } catch { return 'blocked'; } }") == "blocked"
        rows._add(page, "question-1", "Ship now")
        _go(page, "plans", "beta")
        rows._shows(page, "2")
        _open_send(page, width)
        rows._shows(page, "2", "#sum-send-n")
        assert page.locator("#round-confirm").is_visible()
        shown = page.locator("#sum-list").inner_text()
        assert "Ship now" in shown and "The first one" in shown and "could not be shown" not in page.locator("#round-confirm-sub").text_content()
        page.locator("#round-cancel-btn").click()  # and it opens again
        _open_send(page, width)
        last = _send_it(page, directory, "2")
        assert [x["answer"] for x in last["receipt"]] == ["Ship now", "The first one"]


def _is_off(page, directory):
    """The open window has its one sentence, no list, and no way to send."""
    playwright.expect(page.locator("#round-confirm-sub")).to_have_text("The Send window could not be shown. Reload the page; what you typed is kept. Reload")
    assert page.locator("#round-confirm").is_visible() and not page.locator("#sum-list").is_visible() and not page.locator("#sum-gf-host").is_visible()
    assert [page.locator(at).text_content() for at in ("#sum-send-n", "#send-count", "#round-pending-n")] == ["?"] * 3
    assert page.locator("#round-submit-btn").is_disabled() and page.locator("#round-discard-btn").is_disabled()
    page.evaluate("() => AA.send.submit()")
    page.keyboard.press("Meta+Enter")
    page.wait_for_timeout(300)
    assert page.locator("#round-submit-btn").is_disabled() and not _rounds(directory)


@WIDTHS
@pytest.mark.parametrize("part", ["AA.providers.library.pending", "AA.counts", "AnnotateDocs.awayDrafts", "AnnotateDocs.sendables"])
def test_an_error_in_the_count_or_the_list_turns_send_off(tmp_path, monkeypatch, width, part):
    """Review 39, third look: with an error in the Library's count the window said 1, listed one, and the server took both."""
    owner, name = part.rsplit(".", 1)
    broken = f"() => {{ const o = {owner}; window.__whole = o.{name}; o.{name} = () => {{ throw new Error('broken'); }}; AA.changed(); }}"
    whole = f"() => {{ {part} = window.__whole; AA.changed(); }}"
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        rows._shelves(directory)
        _say(base, "question-1", "Ship now")
        _reviewer(base, "api/copy/item1/proposal", {"delta": {"ops": [{"insert": "Better copy.\n"}]}, "base_revision": "r1", "request_id": "00000000-0000-4000-8000-000000000001"})
        page = computer()
        rows._shows(page, "2")
        _type_gf(page, "Typed, not saved")
        rows._shows(page, "3")
        page.evaluate(broken)
        for _ in range(2):  # not stuck: it closes, and opens again
            _open_send(page, width)
            _is_off(page, directory)
            page.locator("#round-cancel-btn").click()
            assert not page.locator("#round-confirm").is_visible()
            rows._shows(page, "3" if part == "AnnotateDocs.awayDrafts" else "?")  # only the window was at fault, or the count
        _open_send(page, width)
        with page.expect_navigation(wait_until="networkidle"):
            page.locator("#round-confirm-sub button").click()
        rows.ready(page)
        rows.feedback(page)
        rows._shows(page, "3")
        if not page.locator("#round-confirm").is_visible():
            _open_send(page, width)
        rows._shows(page, "3", "#sum-send-n")
        page.evaluate(broken)  # with the window open
        rows._polls(page)
        _is_off(page, directory)
        page.evaluate(whole)
        rows._shows(page, "3", "#sum-send-n")
        shown = page.locator("#sum-list").inner_text()
        assert "Ship now" in shown and "Item 1" in shown
        assert page.locator("#sum-gf-ta").input_value() == "Typed, not saved" and "could not be shown" not in page.locator("#round-confirm-sub").text_content()
        _send_it(page, directory, "3")


@WIDTHS
@pytest.mark.parametrize("part", ["AnnotateDocs.sendables", "AnnotateDocs.awayDrafts"])
def test_discard_is_off_and_looks_off_after_an_error_while_a_character_is_composed(tmp_path, monkeypatch, width, part):
    """Review 39, last look: the window is not drawn again while an input method composes, and Discard still worked."""
    owner, name = part.rsplit(".", 1)
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        _say(base, "question-1", "Ship now")
        page = computer()
        rows._shows(page, "1")
        _open_send(page, width)
        discard, color = page.locator("#round-discard-btn"), "b => getComputedStyle(b).color"
        assert discard.is_enabled()
        on = discard.evaluate(color)
        page.locator("#sum-gf-ta").click()
        fire = "kind => document.getElementById('sum-gf-ta').dispatchEvent(new CompositionEvent(kind, { bubbles: true }))"
        page.evaluate(fire, "compositionstart")
        page.evaluate(f"() => {{ const o = {owner}; window.__whole = o.{name}; o.{name} = () => {{ throw new Error('broken'); }}; AA.changed(); }}")
        if part == "AnnotateDocs.sendables":  # a count that fails is known while composing; a fault in the drawing shows with the next draw
            playwright.expect(discard).to_be_disabled()
            assert page.locator("#round-submit-btn").is_disabled() and page.locator("#sum-list").is_visible()  # not drawn again yet
        page.evaluate(fire, "compositionend")
        _is_off(page, directory)
        page.mouse.move(0, 0)
        playwright.expect(discard).not_to_have_css("color", on)
        discard.evaluate("b => { b.disabled = false; b.click(); }")  # not by a press either
        page.wait_for_timeout(500)
        assert _store(directory)[0]["decision"].get("round_pending") and discard.is_disabled()
        page.evaluate(f"() => {{ {part} = window.__whole; AA.changed(); }}")
        playwright.expect(discard).to_be_enabled()
        playwright.expect(discard).to_have_css("color", on)


def test_a_count_asks_for_all_cards_once_and_not_for_each_item(tmp_path, monkeypatch):
    """Review 39: 27,000 cards, 80 findings and 120 Library items made 405 passes, 338 ms for each redraw."""
    with rows._computers(tmp_path, monkeypatch, 1440) as (computer, directory, _base, _sends):
        rows._shelves(directory)  # six findings, six Library items
        page = computer()
        page.wait_for_function("() => AA.providers.library.revisions && AA.counts().library.known")
        assert page.evaluate("""() => { const d = AnnotateDocs, all = d.comments; let asked = 0;
          d.comments = x => { asked++; return all(x); };
          try { AA.once(AA.counts); return asked; } finally { d.comments = all; } }""") == 1
