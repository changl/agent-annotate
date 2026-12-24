"""em5q (smaller fix): saved answers stay on their cards, and Send is never
stopped by a newer version or a slow read.

FLD, 2026-12-23: 14 answers saved on v2235 after v2236 was published; more
than 20 presses of Send and no round request reached the server. A small
synthetic page (none of the reviewer's content) replays it.
"""

import json
import re
import time
import urllib.request

import pytest
from review_fixtures import complete
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends

from agent_annotate.pagegen import generate
from agent_annotate.review_versions import fingerprint, read_draft
from agent_annotate.store import write_json

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

N = 14
CHOICES = {2, 5, 8, 11, 14}  # five answered with an option, the rest in words


PARTS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo",
         "lima", "mike", "november"]


def _cards(changed=None):
    cards = []
    for n in range(1, N + 1):
        request = {"prompt": f"Ship the {PARTS[n - 1]} part?", "context": "Both builds passed.",
                   "recommendation": "now",
                   "options": [{"id": "now", "label": "Ship now", "consequence": "Goes out today"},
                               {"id": "later", "label": "Ship later", "consequence": "Waits a week"}],
                   "evidence": [{"anchor": "s:checks:p1", "label": "Build result"}]}
        if changed and n in changed:
            request = changed[n](json.loads(json.dumps(request)))
        cards.append({"number": n, "anchor_id": f"d:q{n}", "text": f"Choose for the {PARTS[n - 1]} part.","decision_request": request})
    return cards


def _source(tmp_path, version, cards):
    source = tmp_path / "review.md"
    source.write_text(f"---\ntitle: Release review\nversion: {version}\nfull_plan: true\nother_files_required: none\n---\n"
                      "\n## Checks\n\nBuild passed on both machines.\n\n## Questions for Chang\n\n```cards\n"
                      + json.dumps(cards) + "\n```\n")
    return source


def _page(tmp_path, changed=None):
    directory = tmp_path / "review"
    cards = _cards(changed)
    generate(_source(tmp_path, "v1", cards), directory)
    complete(directory)
    created = "2026-10-02T10:00:00Z"
    anchors = {}
    for card in cards:
        comment = dict(card, id=f"question-{card['number']}", author="agent:review-test", created_at=created,
                       version="v1", status="open")
        comment["decision_request"] = dict(card["decision_request"], requested_at=created)
        anchors[card["anchor_id"]] = [comment]
    (directory / "comments.json").write_text(json.dumps({"schema_version": 2, "anchors": anchors, "archived": {}}))
    return directory


def _agent(base, path, body, method="POST"):
    request = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode(),
                                     headers={"X-Annotate-Agent": "agent:review-test", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200
        return json.loads(response.read() or b"{}")


def _publish(tmp_path, directory, base, version, changed=None, numbers=None):
    """The agent publishes the next version through the real ready route, asking every question again (or `numbers`)."""
    cards = [c for c in _cards(changed) if numbers is None or c["number"] in numbers]
    generate(_source(tmp_path, version, cards), directory)
    draft = read_draft(directory, version)
    draft.update(verified=True, fingerprint=fingerprint(directory, version))
    write_json(directory / f".review-drafts/{version}.json", draft)
    _agent(base, "api/comments/batch", {"items": [dict(c, version=version) for c in cards], "idempotency": "anchor",
                                        "publish_version": {"version": version, "preview": draft["preview"]}})


def _store(directory):
    return [c for items in json.loads((directory / "comments.json").read_text())["anchors"].values() for c in items]


def _rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _words(n):
    return f"Answer {n}: deploy part {n} only if QA passes"


def _expected(n):
    """The answer each card's save carries: the option's label and the words, or the words alone."""
    return "Ship now\n\n" + _words(n) if n in CHOICES else _words(n)


def _card(page, n):
    return page.locator(f'#comment-list [data-comment-id="question-{n}"]')


def _save(page, n):
    card = _card(page, n)
    card.locator(f'[data-decision-say-ta="question-{n}"]').fill(_words(n))
    if n in CHOICES:
        card.locator('[data-decision-action="custom"][data-option-id="now"]').click()
    else:
        card.locator('[data-note-action="add"]').click()
    page.wait_for_function("""id => { const c = window.AnnotateDocs.comments().find(c => c.id === id);
        return c && c.decision && !c.decision.pending; }""", arg=f"question-{n}")
    page.wait_for_timeout(300)  # its read after the save, and the redraw


def _requests(page, pattern):
    seen = []
    page.on("request", lambda r: seen.append(r.url) if pattern in r.url and r.method == "POST" else None)
    return seen


def _open_send(page, width):
    if width == 390:
        page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
        page.locator("#round-finish-btn").click()
    else:
        page.locator("#send-btn").click()


def _press_send(page, width):
    """One press; returns what the dialog says if it did not close."""
    _open_send(page, width)
    page.locator("#round-submit-btn").click()
    page.wait_for_function("""() => !document.querySelector('#round-confirm-backdrop.vis')
        || (!document.getElementById('round-submit-btn').textContent.includes('Sending')
            && /newer version|Failed|Not confirmed|Nothing/.test(document.getElementById('round-confirm-sub').textContent))""", timeout=40000)
    return page.evaluate("() => document.querySelector('#round-confirm-backdrop.vis') ? document.getElementById('round-confirm-sub').textContent : null")


class Hold:
    """Real requests matching `glob`, held open in the browser until released. `answered`: the
    server gets each one at once and only its answer is held; otherwise the server gets it on release."""

    def __init__(self, page, glob, answered=False, fail=False, count=None):
        self.page, self.glob, self.answered, self.fail, self.count = page, glob, answered, fail, count
        self.held, self.taken, self.open, self.at = [], 0, True, []
        page.route(glob, self._take)

    def _take(self, route):
        if not self.open or (self.count is not None and self.taken >= self.count):
            return route.fallback()
        self.taken += 1
        if self.fail:
            return route.abort("failed")
        self.at.append(time.monotonic())  # when each held request was asked
        self.held.append((route, route.fetch() if self.answered else None))

    def wait(self, count=1):
        for _ in range(400):
            if len(self.held) >= count:
                return
            self.page.wait_for_timeout(25)
        raise AssertionError(f"{self.glob}: {len(self.held)} held, wanted {count}")

    def release(self, newest_first=False):
        self.open = False  # later requests go through
        for route, response in (self.held[::-1] if newest_first else self.held):
            try:
                route.fulfill(response=response) if response else route.continue_()
            except playwright.Error:
                pass  # the page gave up on it at its own limit
        self.held = []


READS = "**/comments.json*"


def _refuse(page, glob):
    """The server answers these saves with a refusal (a save with no answer at all stops a Send's other drafts)."""
    page.route(glob, lambda route: route.fulfill(status=409, content_type="application/json", body='{"error":"refused"}'))


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("case", ["two-versions", "one-version", "slow-read"])
def test_t1_answers_saved_on_an_older_version_go_with_one_press_of_send(tmp_path, monkeypatch, width, case):
    directory = _page(tmp_path)
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, sends):
        page.set_viewport_size({"width": width, "height": 960})
        page.set_default_timeout(15000)
        base = page.url.split("#")[0]
        rounds_asked = _requests(page, "/api/rounds/submit")
        pushes = _requests(page, "/api/push-session")
        _publish(tmp_path, directory, base, "v2")  # vN+1, while the page is open on vN
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # a poll sees it
        page.wait_for_timeout(500)
        feedback(page)
        for n in range(1, N + 1):
            _save(page, n)
        if case != "one-version":
            _publish(tmp_path, directory, base, "v3")  # vN+2, before Send
        if width == 390:
            page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
        # The reads from the press on are held open until the page's own 10 s limit gives up on them.
        hold = Hold(page, READS) if case == "slow-read" else None
        assert _press_send(page, width) is None
        wait_sends(sends, 1)
        if hold:
            assert hold.held
            hold.release()
        assert len(rounds_asked) == 1 and pushes == []
        rounds = _rounds(directory)
        assert len(rounds) == 1
        got = sorted((a["number"], a["text"]) for a in rounds[0]["answers"])
        assert got == [(n, _expected(n)) for n in range(1, N + 1)]
        assert rounds[0]["version"] == "v1"  # the version on screen when Send was pressed
        newest = "v2" if case == "one-version" else "v3"
        latest = {c["number"]: c for c in _store(directory) if c["version"] == newest}
        assert sorted(latest) == list(range(1, N + 1))
        for n, c in latest.items():
            d = c.get("decision") or {}
            assert d.get("text") == _expected(n) and not d.get("round_pending"), n
        assert not any((c.get("decision") or {}).get("round_pending") for c in _store(directory))


RESOLVED = (1, 2, 3, 5)  # 2 and 5 with an option, 1 and 3 in words


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("where", ["open-page", "after-reload", "after-reload-no-draft"])
def test_t4_resolved_answers_still_unsent_go_once(tmp_path, monkeypatch, width, where):
    directory = _page(tmp_path)
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, sends):
        page.set_viewport_size({"width": width, "height": 960})
        page.set_default_timeout(15000)
        base = page.url.split("#")[0]
        rounds_asked = _requests(page, "/api/rounds/submit")
        feedback(page)
        for n in RESOLVED:
            _save(page, n)
        # The agent resolves them and publishes vN+1 without asking them again.
        _publish(tmp_path, directory, base, "v2", numbers=set(range(1, N + 1)) - set(RESOLVED))
        for n in RESOLVED:
            _agent(base, f"api/comments/question-{n}", {"status": "resolved_in_version", "resolved_in_version": "v2",
                                                        "resolution_anchor_id": "s:checks"}, method="PUT")
        draft = where != "after-reload-no-draft"
        if where.startswith("after-reload"):
            page.reload(wait_until="networkidle")
            ready(page)
            page.wait_for_function("() => document.querySelector('#content-frame').dataset.version === 'v2'")
            feedback(page)
            other = page.locator('#comment-list .citem[data-comment-id]').filter(has_text="Ship the foxtrot part?")
            if draft:
                other.locator("[data-decision-say-ta]").fill(_words(6))
        else:
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_timeout(500)
            _card(page, 6).locator('[data-decision-say-ta="question-6"]').fill(_words(6))
        if width == 390:
            page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
        assert _press_send(page, width) is None
        wait_sends(sends, 1)
        rounds = _rounds(directory)
        assert len(rounds_asked) == 1 and len(rounds) == 1
        got = sorted((a["number"], a["text"]) for a in rounds[0]["answers"])
        assert got == sorted([(n, _expected(n)) for n in RESOLVED] + ([(6, _words(6))] if draft else []))
        cards = {c["id"]: c for c in _store(directory)}
        for n in RESOLVED:
            c = cards[f"question-{n}"]
            assert c["status"] == "resolved_in_version" and not c["decision"].get("round_pending"), n
            assert not any(o.get("number") == n and o["version"] == "v2" for o in cards.values()), n  # not asked again
        # A second press sends nothing, and the page says so plainly.
        send = page.locator("#round-finish-btn" if width == 390 else "#send-btn")
        playwright.expect(send).to_be_disabled()
        playwright.expect(send).to_have_attribute("title", "Nothing to send yet")
        send.click(force=True)
        page.wait_for_timeout(500)
        assert len(rounds_asked) == 1 and len(_rounds(directory)) == 1 and len(sends) == 1


# ── T3: one test per item of parts A and B ─────────────────────────────────

def _decision(page, n):
    return page.evaluate("""id => { const c = window.AnnotateDocs.comments(true).find(c => c.id === id);
        return c ? (c.decision || null) : 'gone'; }""", f"question-{n}")


def _box(page, n):
    """The card's box in the rail; an answered card is a line until opened."""
    card, box = _card(page, n), f'[data-decision-say-ta="question-{n}"]'
    if not card.locator(box).count() and card.locator('[data-action="open-card"]').count():
        card.locator('[data-action="open-card"]').click()
    return card.locator(box).first


def _drafts(page):
    return page.evaluate("""() => JSON.parse(localStorage.getItem(
        Object.keys(localStorage).find(k => k.startsWith('annotate:drafts:') && k.endsWith(':review')) || '') || '{}')""")


def _stored(directory, n):
    return next(c for c in _store(directory) if c["id"] == f"question-{n}")


def _poll(page):
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(400)


def _away_and_back(page):
    """Another tab and back, as app.js switches them: the page shows the store as the last read left it."""
    page.evaluate("async () => { window.AnnotateDocs.park(); await window.AnnotateDocs.activate('review', null, true); }")
    feedback(page)


def _answer(page, n, how):
    card = _card(page, n)
    if how == "choice":
        card.locator('[data-decision-action="custom"][data-option-id="now"]').click()
    else:
        card.locator('[data-note-action="add"]').click()


def _agent_note(base, page, text):
    """The agent writes and a poll brings it: the page holds a newer store than it shows."""
    _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": text, "version": "v1"}]})
    _poll(page)


def _assert_saved(page, n, text, step):
    d = _decision(page, n)
    assert d and d != "gone" and d.get("text") == text and not d.get("pending"), (step, d)
    assert not {"delivery", "monitor_count", "monitor_owner"} & set(page.evaluate(
        "id => Object.keys(window.AnnotateDocs.comments().find(c => c.id === id) || {})", f"question-{n}")), step


@pytest.mark.parametrize("how", ["choice", "words"])
def test_a1_a_failed_read_after_the_save_never_changes_the_card(tmp_path, monkeypatch, how):
    n = 2 if how == "choice" else 1
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _agent_note(base, page, "Agent note before the answer.")
        _box(page, n).fill(_words(n))
        failing = Hold(page, READS, fail=True)
        _answer(page, n, how)
        page.wait_for_timeout(1500)
        _assert_saved(page, n, _expected(n), "after the save, its read failed")
        assert _box(page, n).input_value() == "" and f"say:question-{n}" not in _drafts(page)
        _poll(page)
        _poll(page)
        _assert_saved(page, n, _expected(n), "after polls whose reads failed")
        _away_and_back(page)
        _assert_saved(page, n, _expected(n), "after a tab switch")
        failing.release()
        _poll(page)
        _assert_saved(page, n, _expected(n), "after the reads came back")
        assert _stored(directory, n)["decision"]["text"] == _expected(n)


def test_a1_a_read_asked_before_the_save_never_puts_the_older_card_back(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _agent_note(base, page, "Agent note before the answer.")
        _box(page, 2).fill(_words(2))
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "Agent note during the answer.", "version": "v1"}]})
        older = Hold(page, READS, answered=True, count=1)  # a poll's read, answered by the server before the save
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        older.wait()
        failing = Hold(page, READS, fail=True)
        _answer(page, 2, "choice")
        page.wait_for_timeout(1500)
        _assert_saved(page, 2, _expected(2), "after the save")
        older.release()  # lands now, after the save
        page.wait_for_timeout(500)
        _away_and_back(page)
        _assert_saved(page, 2, _expected(2), "after the older read landed")
        failing.release()


@pytest.mark.parametrize("how", ["choice", "words"])
def test_a2_words_typed_while_the_save_is_on_its_way_stay_whole(tmp_path, monkeypatch, how):
    n = 2 if how == "choice" else 1
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, n).fill("Deploy")
        save = Hold(page, f"**/api/comments/question-{n}/decision*")
        _answer(page, n, how)
        save.wait()
        box = _box(page, n)
        box.click()
        box.press("End")
        box.press_sequentially(" only if QA passes")
        _box(page, 3).fill(_words(3))  # another card, meanwhile
        save.release()
        saved = "Ship now\n\nDeploy" if how == "choice" else "Deploy"
        page.wait_for_function("([id, t]) => (window.AnnotateDocs.comments().find(c => c.id === id).decision || {}).text === t"
                               " && !window.AnnotateDocs.comments().find(c => c.id === id).decision.pending", arg=[f"question-{n}", saved])
        page.wait_for_timeout(800)
        assert _box(page, n).input_value() == "Deploy only if QA passes"
        assert _drafts(page).get(f"say:question-{n}") == "Deploy only if QA passes"
        assert _box(page, 3).input_value() == _words(3) and _drafts(page).get("say:question-3") == _words(3)
        assert _stored(directory, n)["decision"]["text"] == saved


def test_a3_a_late_answer_to_the_earlier_save_never_covers_the_later_one(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        posts = _requests(page, "/api/comments/question-2/decision")
        first = Hold(page, "**/api/comments/question-2/decision*", count=1)  # only the first is held
        _answer(page, 2, "choice")
        first.wait()
        card = _card(page, 2)
        _box(page, 2)  # opens the answered card
        card.locator('[data-decision-action="change"]').first.click()
        card.locator('[data-decision-action="custom"][data-option-id="later"]').click()
        page.wait_for_timeout(800)
        assert not _stored(directory, 2).get("decision")  # the later save waits for the earlier one
        first.release()
        page.wait_for_function("""() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-2').decision || {};
            return d.option_id === 'later' && !d.pending; }""")
        page.wait_for_timeout(800)
        assert len(posts) == 2
        assert _stored(directory, 2)["decision"]["option_id"] == "later"
        assert _decision(page, 2)["option_id"] == "later"
        _poll(page)
        _away_and_back(page)
        assert _decision(page, 2)["option_id"] == "later"


def test_a4_a_confirmation_never_brings_back_a_card_archived_meanwhile(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        save = Hold(page, "**/api/comments/question-2/decision*", answered=True)
        _answer(page, 2, "choice")
        save.wait()
        _agent(base, "api/comments/question-2/archive", {})
        page.evaluate("() => window.AnnotateDocs.reload()")
        failing = Hold(page, READS, fail=True)
        save.release()
        page.wait_for_timeout(1500)
        for step in ("after the late confirmation", "after a tab switch"):
            shown = page.evaluate("() => window.AnnotateDocs.comments(true).filter(c => c.id === 'question-2').map(c => c.status)")
            assert shown == ["archived"], step
            assert page.locator('#comment-list .citem[data-comment-id="question-2"]').count() == 0, step
            _away_and_back(page)
        failing.release()


def _send_click(page):
    page.locator("#send-btn").click()
    page.locator("#round-submit-btn").click()


def _send_done(page):
    page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')"
                           # A result's own words, never the plan's "Nothing to send yet." as the summary closes.
                           " || /Failed|Not confirmed|Nothing new to send|Nothing was sent/.test(document.getElementById('round-confirm-sub').textContent)",
                           timeout=40000)
    return page.evaluate("() => document.querySelector('#round-confirm-backdrop.vis') ? document.getElementById('round-confirm-sub').textContent : null")


def _round_answers(directory):
    return [(a.get("number"), a["text"]) for r in _rounds(directory) for a in r["answers"]]


def _type_into(page, selector, text):
    """A real click and keystrokes where the box is, whatever covers it (a locked page takes neither)."""
    box = page.locator(selector).first.bounding_box()
    page.mouse.click(box["x"] + 5, box["y"] + 5)
    page.keyboard.press("End")
    page.keyboard.type(text)


SUM_BOX = '#sum-list [data-decision-say-ta="question-1"]'


def test_b3_send_takes_the_drafts_at_the_press(tmp_path, monkeypatch):
    # Repair 1: nothing can be typed or chosen during a Send; text typed in the moment before the press is in it.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        decisions = _requests(page, "/api/comments/question-1/decision")
        _box(page, 1).fill("Words one")
        reads = Hold(page, READS)
        page.locator("#send-btn").click()
        page.locator('#sum-list [data-sum-edit="question-1"]').click()  # the summary's own editor for the card
        _type_into(page, SUM_BOX, " and more")  # the moment before the press
        page.locator("#round-submit-btn").click()
        reads.wait()
        _type_into(page, SUM_BOX, " typed during the Send")
        option = page.locator('#sum-list [data-decision-action="custom"][data-id="question-1"][data-option-id="later"]').bounding_box()
        page.mouse.click(option["x"] + 5, option["y"] + 5)  # already there 2: a choice during the Send
        reads.release()
        assert _send_done(page) is None
        wait_sends(sends, 1)
        assert _round_answers(directory) == [(1, "Words one and more")]
        assert len(decisions) == 1 and not _stored(directory, 1)["decision"].get("option_id")
        assert _box(page, 1).input_value() == "" and "say:question-1" not in _drafts(page)


def test_b4_a_save_on_its_way_at_the_press_goes_first_and_once(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        decisions = _requests(page, "/api/comments/question-2/decision")
        replies = _requests(page, "/api/comments/question-2/reply")
        _box(page, 2).fill(_words(2))
        save = Hold(page, "**/api/comments/question-2/decision*")
        _answer(page, 2, "choice")
        save.wait()
        _send_click(page)
        page.wait_for_timeout(500)
        save.release()
        assert _send_done(page) is None
        wait_sends(sends, 1)
        assert len(decisions) == 1 and replies == []
        assert _round_answers(directory) == [(2, _expected(2))]


def test_b5_a_draft_whose_save_fails_during_send_is_held_back_with_its_card(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1).fill("Old words")
        _answer(page, 1, "words")
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-1').decision; return d && !d.pending; }")
        page.wait_for_timeout(500)
        _box(page, 1).fill("New words")  # on the answered card: goes with it at Send
        _box(page, 3).fill("Words three")
        _refuse(page, "**/api/comments/question-1/*")  # refused with an answer: only this card is held
        _send_click(page)
        assert "Failed to send 1 item" in (_send_done(page) or "")
        wait_sends(sends, 1)
        assert _round_answers(directory) == [(3, "Words three")]
        assert "Old words" not in json.dumps(_rounds(directory))
        stored = _stored(directory, 1)
        assert stored["decision"]["text"] == "Old words" and stored["decision"].get("round_pending")
        assert _box(page, 1).input_value() == "New words" and _drafts(page).get("say:question-1") == "New words"


def test_b6_words_on_a_reworded_question_stay_with_the_card_they_were_typed_on(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _box(page, 3).fill(_words(3))
        _box(page, 4).fill(_words(4))
        _publish(tmp_path, directory, base, "v2", changed={3: lambda r: dict(r, prompt="Ship the charlie part this week?")})
        _poll(page)
        assert _send_done_after_click(page) is None
        wait_sends(sends, 1)
        answers = {a["comment_id"]: a["text"] for r in _rounds(directory) for a in r["answers"]}
        v2 = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        assert _words(3) in answers.get("question-3", "")
        assert answers.get(v2[4]) == _words(4)
        assert v2[3] not in answers
        assert _words(3) not in json.dumps(next(c for c in _store(directory) if c["id"] == v2[3]))


def _send_done_after_click(page):
    _send_click(page)
    return _send_done(page)


# ── Add-on 2 ───────────────────────────────────────────────────────────────

def _round_times(page):
    t = {}
    page.on("request", lambda r: t.setdefault("asked", time.monotonic())
            if "/api/rounds/submit" in r.url and r.method == "POST" else None)
    page.on("response", lambda r: t.setdefault("answered", time.monotonic()) if "/api/rounds/submit" in r.url else None)
    return t


def _sent_state(page, n):
    return page.evaluate("""id => { const c = window.AnnotateDocs.comments().find(c => c.id === id) || {};
        const line = document.querySelector('#comment-list [data-comment-id="' + id + '"]');
        return { pending: !!(c.decision && c.decision.round_pending), section: line?.closest('[data-section]')?.dataset.section || null }; }""",
                         f"question-{n}")


def test_p1_send_never_sits_on_slow_reads_and_a_late_read_undoes_nothing(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(40000)
        feedback(page)
        _save(page, 2)  # an answer saved before
        _box(page, 1).fill(_words(1))  # and words typed, saved by Send
        times = _round_times(page)
        reads = Hold(page, READS, answered=True)  # every read from the press on: answered by the server at once, held
        pressed = time.monotonic()
        _send_click(page)
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=40000)
        closed = time.monotonic()
        wait_sends(sends, 1)
        assert "asked" in times and times["asked"] - pressed < 5, times["asked"] - pressed
        assert closed - times["answered"] < 5, closed - times["answered"]
        assert sorted(_round_answers(directory)) == [(1, _words(1)), (2, _expected(2))]
        for n in (1, 2):
            assert _sent_state(page, n) == {"pending": False, "section": "waiting"}, ("at the result", n)
        # Repair 1 (16): the bad order. The reads given up on before the round (they show both cards
        # pending) land first, while the read-back is still out; they are skipped.
        for _ in range(80):  # the read-back is asked before the result shows; wait for it to be held here
            if any(at > times["answered"] for at in reads.at[:len(reads.held)]):
                break
            page.wait_for_timeout(25)
        before = [h for h, at in zip(reads.held, reads.at) if at < times["asked"]]
        back = [h for h, at in zip(reads.held, reads.at) if at > times["answered"]]
        assert len(before) >= 2 and len(back) == 1, (len(before), len(back))
        reads.held = before
        reads.release()
        page.wait_for_timeout(1000)
        for n in (1, 2):
            assert _sent_state(page, n) == {"pending": False, "section": "waiting"}, ("after the older reads", n)
        reads.held = back
        reads.release()
        page.wait_for_timeout(1500)
        _away_and_back(page)
        for n in (1, 2):
            assert _sent_state(page, n) == {"pending": False, "section": "waiting"}, ("after the late reads", n)
        assert _box(page, 1).input_value() == ""
        playwright.expect(page.locator("#send-btn")).to_be_disabled()


@pytest.mark.parametrize("surface", ["rail", "document"])
def test_p2_a_note_on_its_way_at_the_press_goes_first_and_once(tmp_path, monkeypatch, surface):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1).fill("Old words")
        _answer(page, 1, "words")
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-1').decision; return d && !d.pending; }")
        page.wait_for_timeout(500)
        replies = _requests(page, "/api/comments/question-1/reply")
        note = Hold(page, "**/api/comments/question-1/reply*")
        if surface == "rail":
            _box(page, 1).fill("A note")
            _card(page, 1).locator('[data-note-action="add"]').click()
        else:
            doc = page.frame_locator("#content-frame").locator('[data-strip-item="question-1"]')
            if doc.locator('[data-decision-action="unfold"]').count():
                doc.locator('[data-decision-action="unfold"]').first.click()
            doc.locator('[data-decision-say-ta="question-1"]').fill("A note")
            doc.locator('[data-note-action="add"]').click()
        note.wait()
        _send_click(page)
        page.wait_for_timeout(500)
        note.release()
        assert _send_done(page) is None
        wait_sends(sends, 1)
        assert len(replies) == 1
        assert _round_answers(directory) == [(1, "Old words\n\nA note")]


def _edit_note(page, text):
    card = _card(page, 1)
    _box(page, 1)  # opens the answered card
    card.locator('[data-note-action="edit"]').last.click()
    key = card.locator('[data-note-action="save"]').last.get_attribute("data-key")
    card.locator(f'[data-note-edit="question-1"][data-key="{key}"]').fill(text)
    card.locator(f'[data-note-action="save"][data-key="{key}"]').click()


@pytest.mark.parametrize("outcome", ["confirmed", "fails"])
def test_p2_a_note_edit_on_its_way_at_the_press_goes_first_or_holds_its_card(tmp_path, monkeypatch, outcome):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1).fill("Old words")
        _answer(page, 1, "words")
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-1').decision; return d && !d.pending; }")
        page.wait_for_timeout(500)
        _box(page, 1).fill("Note one")
        _card(page, 1).locator('[data-note-action="add"]').click()
        page.wait_for_function("() => (window.AnnotateDocs.comments().find(c => c.id === 'question-1').replies || []).some(r => r.text === 'Note one')")
        page.wait_for_timeout(500)
        _box(page, 3).fill("Words three")
        edit = Hold(page, re.compile(r"/api/comments/question-1/replies/"))  # on its way when Send is pressed
        _edit_note(page, "Note two")
        edit.wait()
        _send_click(page)
        page.wait_for_timeout(500)
        if outcome == "fails":
            for route, _ in edit.held:
                route.abort("failed")
            edit.held = []
        else:
            edit.release()
        _send_done(page)
        wait_sends(sends, 1)
        answers = _round_answers(directory)
        if outcome == "confirmed":
            assert sorted(answers) == [(1, "Old words\n\nNote two (edited)"), (3, "Words three")]
        else:
            assert answers == [(3, "Words three")]
            assert "Note one" not in json.dumps(_rounds(directory))


def test_p3_sent_cards_turn_sent_when_a_save_overtakes_the_read_back(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(40000)
        feedback(page)
        _save(page, 2)
        times = _round_times(page)
        saves = _requests(page, "/api/comments/question-5/decision")
        reads = Hold(page, READS)
        _send_click(page)
        # Repair 1 (16): the read-back is asked, and the result shown, before the unrelated save.
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=40000)
        reads.wait(2)
        assert "answered" in times and reads.at[-1] > times["answered"]
        _card(page, 5).locator('[data-decision-action="custom"][data-option-id="now"]').click()
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-5').decision; return d && !d.pending; }")
        assert saves
        reads.release()
        page.wait_for_timeout(1500)
        assert _sent_state(page, 2) == {"pending": False, "section": "waiting"}
        assert _sent_state(page, 5)["pending"]


class Gate:
    """Each matching read is held (answered by the server, held here), failed or let through, as `mode` says when it is asked."""

    def __init__(self, page, pattern):
        self.mode, self.held, self.log = "pass", [], []
        page.route(pattern, self._take)

    def _take(self, route):
        self.log.append(self.mode)
        if self.mode == "fail":
            return route.abort("failed")
        if self.mode == "hold":
            return self.held.append((route, route.fetch()))
        route.fallback()

    def wait(self, page):
        for _ in range(400):
            if self.held:
                return
            page.wait_for_timeout(25)
        raise AssertionError("no read held")

    def land(self):
        route, response = self.held.pop(0)
        route.fulfill(response=response)


def test_p3_earlier_feedback_draws_when_two_saves_overtake_its_reads(tmp_path):
    from test_keep_drafts import _directory, _session
    from test_page_budget import _long_history

    directory = _directory(tmp_path)
    _long_history(directory, 2)  # older cards the page view leaves out: Earlier feedback reads the whole store
    with _session(tmp_path, directory) as (page, _base, _):
        gate = Gate(page, re.compile(r"comments\.json\?view=poll"))
        gate.mode = "hold"
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        box = page.locator('#comment-list [data-decision-say-ta="question-11"]').first
        for i in range(2):  # an answer, then a note on it: two saves, each confirmed while a whole-store read is out
            gate.wait(page)
            gate.mode = "fail"  # Repair 1 (16): the save's own read fails, so it cannot bring the whole store instead
            if i:
                page.locator('#comment-list [data-comment-id="question-11"] [data-action="open-card"]').click()
            box.fill(f"Earlier test words {i}")
            page.locator('#comment-list [data-comment-id="question-11"] [data-note-action="add"]').click()
            page.wait_for_function("""t => (window.AnnotateDocs.comments().find(c => c.id === 'question-11').replies || [])
                .some(r => (r.text || '').includes(t))""", arg=f"Earlier test words {i}")
            gate.mode = "hold" if i == 0 else "pass"  # Earlier feedback's next read: held once more, then through
            gate.land()  # lands after the save: skipped
        page.wait_for_timeout(3000)
        # Its read, the save's, its read again, the save's, then its third read.
        assert gate.log[:5] == ["hold", "fail", "hold", "fail", "pass"], gate.log
        body = page.locator("#sec-body-earlier")
        assert "Loading earlier feedback" not in body.inner_text()
        assert body.locator("[data-comment-id]").count() > 0


# ── Repair 1 ───────────────────────────────────────────────────────────────

def _reviewer(base, path, body):
    """The reviewer in another tab (the server's local author)."""
    request = urllib.request.Request(base + path, method="POST", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 200


def _locked(page):
    return page.evaluate("() => [...document.body.children].filter(el => el.inert).length")


def _confirmed(page, n):
    page.wait_for_function("id => { const d = window.AnnotateDocs.comments().find(c => c.id === id).decision; return d && !d.pending; }",
                           arg=f"question-{n}")
    page.wait_for_timeout(300)


def test_r1_nothing_else_happens_while_a_send_runs(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        rounds = _requests(page, "/api/rounds/submit")
        decisions = _requests(page, "/api/comments/question-3/decision")
        _box(page, 1).fill(_words(1))
        sections = page.evaluate("() => [...document.querySelectorAll('[data-section-toggle]')].map(b => b.getAttribute('aria-expanded'))")
        page.locator("#send-btn").click()
        held = Hold(page, "**/api/rounds/submit*")
        page.locator("#round-submit-btn").click()
        held.wait()
        # Every way in: the summary's own controls, the backdrop, the rail, the tabs, the document, keys.
        pencil = page.locator('#sum-list [data-sum-edit="question-1"]').bounding_box()
        page.mouse.click(pencil["x"] + 4, pencil["y"] + 4)
        page.mouse.click(1430, 950)  # the backdrop, over the rail
        page.mouse.click(300, 400)  # the backdrop, over the document
        page.mouse.click(300, 25)  # the header and its tabs
        page.keyboard.type("typed during the Send")
        for key in ("Escape", "Meta+Enter", "Control+Enter", "ArrowDown", "Enter"):
            page.keyboard.press(key)
        page.wait_for_timeout(500)
        assert page.locator("#round-confirm-backdrop.vis").count() == 1, "the summary stays open"
        assert page.locator("#sum-list .sum-edit").count() == 0, "no editor opens"
        assert len(rounds) == 1 and decisions == []
        assert set(_drafts(page)) <= {"say:question-1"}, _drafts(page)
        assert page.evaluate("() => [...document.querySelectorAll('[data-section-toggle]')].map(b => b.getAttribute('aria-expanded'))") == sections
        assert page.locator("#send-live").text_content() == "Sending to the agent…"
        held.release()
        assert _send_done(page) is None
        wait_sends(sends, 1)
        page.wait_for_timeout(300)
        assert _locked(page) == 0
        assert page.evaluate("document.activeElement.id") == "frame-area"
        assert page.locator("#send-live").text_content() == page.locator("#send-note").text_content()
        assert _round_answers(directory) == [(1, _words(1))]


def test_r1_a_send_whose_round_request_never_answers_ends_and_frees_the_page(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1).fill(_words(1))
        Hold(page, "**/api/rounds/submit*")  # never answered
        started = time.monotonic()
        _send_click(page)
        note = _send_done(page)
        assert note and "Not confirmed" in note and time.monotonic() - started < 25  # Repair 2 (T1): no answer is not "Failed"
        assert _locked(page) == 0 and page.locator("#round-submit-btn").is_enabled()
        assert page.evaluate("document.activeElement.id") == "round-submit-btn"
        assert _decision(page, 1)["text"] == _words(1) and _decision(page, 1)["round_pending"]  # saved, still to send
        page.locator("#round-cancel-btn").click()
        _box(page, 3).fill("Words three")  # the page takes input again
        assert _box(page, 3).input_value() == "Words three"


def test_r1_a_late_read_back_never_rewrites_a_newer_summary(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1).fill("Words one")
        _box(page, 3).fill("Words three")
        _refuse(page, "**/api/comments/question-1/*")  # refused with an answer: only this card is held
        reads = Hold(page, READS)
        _send_click(page)
        assert "Failed to send 1 item" in (_send_done(page) or "")
        page.locator("#round-cancel-btn").click()  # Back, then the summary again
        _open_send(page, 1440)
        assert "Failed" not in page.locator("#round-confirm-sub").text_content()
        reads.release()  # the first Send's read-back lands now
        page.wait_for_timeout(1500)
        assert "Failed" not in page.locator("#round-confirm-sub").text_content()


def test_r1_an_answer_from_another_tab_is_not_shown_as_sent(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _save(page, 2)
        held = Hold(page, "**/api/rounds/submit*", answered=True)  # the round is in; its answer is held
        _send_click(page)
        held.wait()
        _reviewer(base, "api/comments/question-2/decision",
                  {"verdict": "select", "option_id": "later", "text": "Ship later", "defer_push": True})
        _poll(page)  # this tab reads the other tab's answer
        held.release()
        assert _send_done(page) is None
        page.wait_for_timeout(1500)
        for step in ("after the Send", "after a tab switch"):
            d = _decision(page, 2)
            assert d["option_id"] == "later" and d.get("round_pending"), (step, d)
            _away_and_back(page)
        assert _stored(directory, 2)["decision"]["round_pending"]


def _free_port():
    import socket
    for port in range(18700, 18800):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    pytest.fail("no sandbox port available in 18700-18799")


def test_r1_plan_feedback_goes_to_the_plan_it_was_typed_on(tmp_path):
    from test_card_layout import _serve
    from test_draft_document_keys import _drafts as _plan_drafts
    from test_draft_document_keys import _open, _type_gf

    slug_dir = _open(tmp_path)
    process, base = _serve(tmp_path, slug_dir, port=_free_port())
    try:
        with playwright.sync_playwright() as runner:
            browser = runner.chromium.launch(executable_path=str(CHROME), headless=True,
                                             args=["--use-mock-keychain", "--password-store=basic"])
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.set_default_timeout(20000)
            page.goto(base + "#view=plans&plan=alpha", wait_until="networkidle")
            ready(page)
            playwright.expect(page.frame_locator("#content-frame").locator("h1")).to_have_text("Alpha")
            _type_gf(page, "Alpha feedback")
            reads = Hold(page, READS)
            _send_click(page)
            reads.wait()
            page.evaluate("() => window.AA.go({view: 'plans', plan: 'beta'})")  # as a click would, were the page not locked
            page.wait_for_function("() => window.AnnotateDocs.planId() === 'beta'")
            reads.release()
            _send_done(page)
            page.wait_for_timeout(500)
            created = [c for c in _store(slug_dir) if c.get("text") == "Alpha feedback"]
            assert [c.get("doc") for c in created] == ["plan:alpha"]
            assert "gf" not in _plan_drafts(page, "alpha")
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_r1_words_on_a_withdrawn_question_stay_with_their_card(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _box(page, 3).fill(_words(3))
        _publish(tmp_path, directory, base, "v2", changed={3: lambda r: dict(r, prompt="Ship the charlie part this week?")})
        # The state the review probed: v1's question withdrawn, its request kept under `withdrawn`. The
        # server's own routes cannot reach it (a withdrawn number is not asked again: 409, "use #15").
        store = json.loads((directory / "comments.json").read_text())
        old = store["anchors"]["d:q3"][0]
        assert old["id"] == "question-3"
        old["withdrawn"] = {"reason": "Reworded", "ts": "2026-10-02T11:00:00Z", "by": "agent:review-test",
                            "decision_request": old.pop("decision_request")}
        write_json(directory / "comments.json", store)
        _poll(page)
        _send_done_after_click(page)
        page.wait_for_timeout(500)
        v2 = {c["number"]: c for c in _store(directory) if c["version"] == "v2"}
        assert 3 in v2, sorted(v2)
        assert _words(3) not in json.dumps(v2[3])
        assert _words(3) in json.dumps(_stored(directory, 3))


def test_r1_feedback_alone_goes_only_with_a_request_that_carries_it(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        if not page.locator("#gf-ta").is_visible():
            page.locator("#general-feedback-toggle").click()
        page.locator("#gf-ta").fill("General words")
        calls = []
        page.on("request", lambda r: calls.append(r.url) if r.method == "POST" and re.search(r"push-session|rounds/submit", r.url) else None)
        reads = Hold(page, READS)  # both reads of the Send run past its limit
        assert _send_done_after_click(page) is None
        wait_sends(sends, 1)
        assert len(calls) == 1, calls
        general = [c for c in _store(directory) if c.get("text") == "General words"]
        assert len(general) == 1 and general[0].get("flagged_for_session")
        reads.release()


def test_r1_a_skipped_read_back_still_shows_the_page_after_send(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(40000)
        base = page.url.split("#")[0]
        feedback(page)
        _save(page, 2)
        times = _round_times(page)
        failing = Hold(page, READS, fail=True)  # every read after these two fails, the save's own included
        back = Hold(page, READS, count=2)  # the read before the round, then the read-back
        _send_click(page)
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=40000)
        back.wait(2)
        assert back.at[-1] > times["answered"]  # the read-back, asked before what follows
        _agent(base, "api/comments/question-2/reply", {"text": "Agent reply after the round."})  # only a read brings it
        _card(page, 5).locator('[data-decision-action="custom"][data-option-id="now"]').click()
        _confirmed(page, 5)
        failing.open = False
        back.release()  # both land after the save: skipped, and the page reads once more
        page.wait_for_function("""() => (window.AnnotateDocs.comments().find(c => c.id === 'question-2').replies || [])
            .some(r => (r.text || '').includes('Agent reply after the round.'))""", timeout=4000)
        assert _sent_state(page, 2)["pending"] is False and _decision(page, 5)["option_id"] == "now"


def test_r1_a_held_card_keeps_its_other_draft_in_its_box(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        decisions = _requests(page, "/api/comments/question-1/decision")
        replies = _requests(page, "/api/comments/question-1/reply")
        _box(page, 1).fill("First words")
        save = Hold(page, "**/api/comments/question-1/decision*", count=1)
        _answer(page, 1, "words")
        save.wait()
        _box(page, 1).fill("Other words")
        _box(page, 3).fill("Words three")
        _send_click(page)
        page.wait_for_timeout(500)
        for route, _ in save.held:
            route.abort("failed")
        save.held = []
        assert "Failed to send 1 item" in (_send_done(page) or "")
        wait_sends(sends, 1)
        assert len(decisions) == 1 and replies == []
        assert _round_answers(directory) == [(3, "Words three")]
        page.locator("#round-cancel-btn").click()
        assert _box(page, 1).input_value() == "Other words" and _drafts(page).get("say:question-1") == "Other words"


def test_r1_a_save_that_never_answers_fails_at_its_limit_and_the_next_one_goes(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        Hold(page, "**/api/comments/question-2/decision*", count=1)  # never answered
        _box(page, 2).fill("Words two")
        _answer(page, 2, "choice")
        started = time.monotonic()
        page.wait_for_function("() => !window.AnnotateDocs.comments().find(c => c.id === 'question-2').decision", timeout=25000)
        assert 14 < time.monotonic() - started < 20
        assert _box(page, 2).input_value() == "Words two"
        _answer(page, 2, "choice")  # the next save on the card goes
        _confirmed(page, 2)
        assert _stored(directory, 2)["decision"]["text"] == "Ship now\n\nWords two"


def test_r1_a_failed_edit_of_a_sent_note_is_named_and_kept(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1).fill("Old words")
        _answer(page, 1, "words")
        _confirmed(page, 1)
        _box(page, 1).fill("Note one")
        _card(page, 1).locator('[data-note-action="add"]').click()
        page.wait_for_function("() => (window.AnnotateDocs.comments().find(c => c.id === 'question-1').replies || []).some(r => r.text === 'Note one')")
        assert _send_done_after_click(page) is None  # both sent
        wait_sends(sends, 1)
        _box(page, 3).fill("Words three")
        edit = Hold(page, re.compile(r"/api/comments/question-1/replies/"))
        _edit_note(page, "Note two")
        edit.wait()
        _send_click(page)
        page.wait_for_timeout(500)
        for route, _ in edit.held:
            route.abort("failed")
        edit.held = []
        note = _send_done(page) or ""
        assert "#1 · your edit" in note, note
        wait_sends(sends, 2)
        assert (3, "Words three") in _round_answers(directory)
        assert "Note two" in json.dumps(_drafts(page))


def test_r1_two_failed_choices_leave_the_card_as_saved(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        posts = Hold(page, "**/api/comments/question-2/decision*")
        _answer(page, 2, "choice")
        posts.wait()
        card = _card(page, 2)
        _box(page, 2)  # opens the answered card
        card.locator('[data-decision-action="change"]').first.click()
        card.locator('[data-decision-action="custom"][data-option-id="later"]').click()
        for _ in range(2):  # each fails in turn
            posts.wait()
            route, _ = posts.held.pop(0)
            route.abort("failed")
        page.wait_for_timeout(800)
        assert _decision(page, 2) is None


def test_r1_a_box_behind_the_draft_clears_with_it(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1)  # the rail's box is drawn
        doc = page.frame_locator("#content-frame").locator('[data-strip-item="question-1"]')
        if doc.locator('[data-decision-action="unfold"]').count():
            doc.locator('[data-decision-action="unfold"]').first.click()
        doc.locator('[data-decision-say-ta="question-1"]').fill("Deploy")  # typed in the document; the rail's box follows
        save = Hold(page, "**/api/comments/question-1/decision*")
        doc.locator('[data-decision-action="custom"][data-option-id="now"]').click()  # the words go with the choice
        save.wait()
        page.locator('#comment-list [data-decision-say-ta="question-1"]').evaluate("ta => { ta.value = 'Depl'; }")  # a mirror behind
        save.release()  # the draft still reads "Deploy": cleared, and a redraw must not read "Depl" back
        _confirmed(page, 1)
        _away_and_back(page)
        assert "say:question-1" not in _drafts(page), _drafts(page)
        assert _stored(directory, 1)["decision"]["text"] == "Ship now\n\nDeploy"


CONSEQUENCES = {"now": "Goes out today", "later": "Waits a week"}


def test_r1_the_same_consequences_in_another_order_are_the_same_question(tmp_path, monkeypatch):
    directory = _page(tmp_path, changed={4: lambda r: dict(r, consequences=CONSEQUENCES)})
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _box(page, 4).fill(_words(4))
        _publish(tmp_path, directory, base, "v2", changed={4: lambda r: dict(r, consequences=dict(reversed(CONSEQUENCES.items())))})
        _poll(page)
        assert _send_done_after_click(page) is None
        wait_sends(sends, 1)
        v2 = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        answers = {a["comment_id"]: a["text"] for r in _rounds(directory) for a in r["answers"]}
        assert answers.get(v2[4]) == _words(4), answers


def test_r1_a_failed_read_after_send_leaves_the_result(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        feedback(page)
        _box(page, 1).fill(_words(1))
        page.evaluate("() => { window.AnnotateDocs.reload = () => Promise.reject(new Error('read-back failed')); }")
        assert _send_done_after_click(page) is None
        page.wait_for_timeout(800)
        assert errors == []
        assert re.search(r"(Sent to session|Waiting for the agent) \(1\)", page.locator("#send-note").text_content())


# ── Repair 1b ──────────────────────────────────────────────────────────────

def test_r1b_drafts_share_one_limit_and_a_save_with_no_answer_stops_the_rest(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(60000)
        feedback(page)
        _save(page, 2)  # saved before: still goes
        posts = _requests(page, "/decision")
        for n in (1, 3, 4):
            _box(page, n).fill(_words(n))
        Hold(page, re.compile(r"/api/comments/question-\d+/(decision|reply)"))  # a stalled connection: no answer at all
        started = time.monotonic()
        _send_click(page)
        note = _send_done(page) or ""
        took = time.monotonic() - started
        assert took < 30, took  # one 15 s limit for all drafts, not 15 s each
        assert len(posts) == 1, posts  # the rest were not tried
        assert "Failed to send 3 items" in note and all(f"#{n}" in note for n in (1, 3, 4)), note
        wait_sends(sends, 1)
        assert _round_answers(directory) == [(2, _expected(2))]
        page.locator("#round-cancel-btn").click()
        for n in (1, 3, 4):
            assert _box(page, n).input_value() == _words(n)


def test_r1b_a_save_the_server_refuses_holds_only_its_own_card(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        for n in (1, 3, 4):
            _box(page, n).fill(_words(n))
        page.route(re.compile(r"/api/comments/question-1/decision"),
                   lambda route: route.fulfill(status=409, content_type="application/json", body='{"error":"refused"}'))
        _send_click(page)
        note = _send_done(page) or ""
        assert "Failed to send 1 item" in note and "#1" in note, note
        wait_sends(sends, 1)
        assert sorted(_round_answers(directory)) == [(3, _words(3)), (4, _words(4))]


def test_r1b_a_discard_that_never_answers_ends_and_keys_work(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _save(page, 2)
        Hold(page, "**/api/rounds/discard*")  # never answered
        _open_send(page, 1440)
        started = time.monotonic()
        page.locator("#round-discard-btn").click()
        page.wait_for_function("() => /Failed to discard/.test(document.getElementById('round-confirm-sub').textContent)", timeout=25000)
        assert time.monotonic() - started < 20
        assert page.locator("#round-discard-btn").is_enabled() and page.locator("#round-submit-btn").is_enabled()
        page.keyboard.press("Escape")  # keys work again: Escape closes the summary
        playwright.expect(page.locator("#round-confirm-backdrop.vis")).to_have_count(0)
        _box(page, 3).press_sequentially("Typed after")
        assert _box(page, 3).input_value() == "Typed after"


# ── Repair 2 ───────────────────────────────────────────────────────────────

def _replies(page, n):
    return page.evaluate("id => (window.AnnotateDocs.comments().find(c => c.id === id).replies || []).map(r => r.text)", f"question-{n}")


def _note_on_answered(page):
    """#1 answered in words, then a note on it, both saved and still to send."""
    _box(page, 1).fill("Old words")
    _answer(page, 1, "words")
    _confirmed(page, 1)
    _box(page, 1).fill("Note one")
    _card(page, 1).locator('[data-note-action="add"]').click()
    page.wait_for_function("() => (window.AnnotateDocs.comments().find(c => c.id === 'question-1').replies || []).some(r => r.text === 'Note one')")
    page.wait_for_timeout(500)


def _change_reply(page, glob, change):
    """The server's real answer, changed on its way back (as another server version would answer)."""
    def take(route):
        response = route.fetch()
        body = response.json()
        change(body)
        route.fulfill(response=response, body=json.dumps(body))
    page.route(glob, take)


def test_r2_l1_the_page_unlocks_without_its_status_line(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        feedback(page)
        _box(page, 1).fill(_words(1))
        page.evaluate("() => document.getElementById('send-live').remove()")
        assert _send_done_after_click(page) is None
        wait_sends(sends, 1)
        page.wait_for_timeout(300)
        assert _locked(page) == 0 and errors == [], errors
        _box(page, 3).press_sequentially("Typed after")
        assert _box(page, 3).input_value() == "Typed after"


def test_r2_l2_commands_from_the_document_wait_out_a_send(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _box(page, 1).fill(_words(1))
        url = page.url
        held = Hold(page, "**/api/rounds/submit*")
        _send_click(page)
        held.wait()
        frame = page.locator("#content-frame").element_handle().content_frame()
        frame.evaluate("""u => { parent.postMessage({ type: 'annotate:navigate', url: u }, '*');
            parent.postMessage({ type: 'annotate:key', key: 'Escape' }, '*'); }""", base + "elsewhere.html")
        page.wait_for_timeout(500)
        assert page.url == url and page.locator("#round-confirm-backdrop.vis").count() == 1
        held.release()
        assert _send_done(page) is None
        wait_sends(sends, 1)
        page.wait_for_timeout(500)
        assert page.url == url and _round_answers(directory) == [(1, _words(1))]


MENU_OPEN = "() => document.getElementById('aa-tabs-menu').open"


def test_r2_l2_browser_back_during_a_send_is_followed_after_it(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        page.evaluate("() => { location.hash = '#view=review&cats=open'; }")  # an address that opens the tabs menu
        page.wait_for_function(MENU_OPEN)
        page.evaluate("() => { location.hash = '#view=review'; }")
        page.wait_for_function(f"() => !({MENU_OPEN})()")
        _box(page, 1).fill(_words(1))
        held = Hold(page, READS)  # the read before the round: no document job is running then
        _send_click(page)
        held.wait()
        page.go_back(wait_until="commit")  # the browser's Back, which no key handler sees
        page.wait_for_timeout(500)
        assert "cats=open" in page.url and not page.evaluate(MENU_OPEN), "held while the Send runs"
        assert page.locator("#round-confirm-backdrop.vis").count() == 1
        held.release()
        assert _send_done(page) is None
        wait_sends(sends, 1)
        page.wait_for_function(MENU_OPEN)  # followed once it is over
        assert _round_answers(directory) == [(1, _words(1))]


def test_r2_l2_a_document_load_ahead_of_the_send_never_holds_it_past_its_limit(tmp_path):
    from test_card_layout import _serve
    from test_draft_document_keys import _open, _type_gf

    slug_dir = _open(tmp_path)
    process, base = _serve(tmp_path, slug_dir, port=_free_port())
    try:
        with playwright.sync_playwright() as runner:
            browser = runner.chromium.launch(executable_path=str(CHROME), headless=True,
                                             args=["--use-mock-keychain", "--password-store=basic"])
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.set_default_timeout(20000)
            page.goto(base + "#view=review", wait_until="networkidle")
            ready(page)
            _type_gf(page, "Review words")
            posts = _requests(page, "/api/comments")
            # A plan load queued ahead of the Send that does not end. (Its real read stops at 10 s; a stalled
            # fetch stands in for any job that outlasts the Send's limit.)
            page.evaluate("""() => { const f = window.fetch;
                window.fetch = (u, o) => !String(u).includes('api/plans/beta') ? f(u, o)
                    : new Promise(go => { window.__endLoad = () => go(f(u)); }); }""")
            page.evaluate("() => { window.AnnotateDocs.selectPlan('beta'); }")
            page.wait_for_function("() => !!window.__endLoad")
            started = time.monotonic()
            _send_click(page)
            note = _send_done(page) or ""
            assert time.monotonic() - started < 25 and "Not sent: General feedback" in note, note
            page.evaluate("() => window.__endLoad()")  # the load ends, then the Send's turn comes: it is over, so it posts nothing
            page.wait_for_timeout(2000)
            assert posts == [] and not [c for c in _store(slug_dir) if c.get("text") == "Review words"]
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_r2_t1_a_round_recorded_with_its_answer_lost_then_a_second_press(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(40000)
        feedback(page)
        _box(page, 1).fill(_words(1))
        Hold(page, READS, fail=True)  # no read brings the server's state back
        Hold(page, "**/api/rounds/submit*", answered=True, count=1)  # the server records the round; its answer never comes
        _send_click(page)
        note = _send_done(page) or ""
        assert note.startswith("Not confirmed") and "#1" in note and "Not sent" not in note and "Failed" not in note, note
        assert "pressing Send again is safe" in note
        wait_sends(sends, 1)
        page.locator("#round-submit-btn").click()  # the reviewer presses again, on the page as it was
        page.wait_for_function("() => /Nothing new/.test(document.getElementById('round-confirm-sub').textContent)", timeout=40000)
        assert page.locator("#round-confirm-sub").text_content() == "Nothing new to send: #1 had already gone."
        page.wait_for_timeout(1000)
        assert len(sends) == 1 and _round_answers(directory) == [(1, _words(1))]
        assert not re.search(r"Sent to session|Waiting for the agent", page.locator("#send-note").text_content() or "")


def test_r2_the_line_on_a_send_that_sent_nothing_stays_after_the_read_recovers(tmp_path, monkeypatch):
    from test_page_budget import _long_history

    directory = _page(tmp_path)
    _long_history(directory, 2)  # older cards the page view leaves out: a whole-store read can land after the result
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, sends):
        page.set_default_timeout(40000)
        feedback(page)
        reads = Hold(page, re.compile(r"comments\.json\?view=poll"))  # whole-store reads wait, then recover
        page.evaluate("() => window.AA.rail.setTab('history')")  # History asks for the whole store
        reads.wait()
        page.evaluate("() => window.AA.rail.setTab('feedback')")
        _box(page, 1).fill(_words(1))
        page.route("**/api/rounds/submit*", lambda route: route.abort("failed"))  # the round gets no answer
        _send_click(page)
        note = _send_done(page) or ""
        assert note.startswith("Not confirmed"), note
        reads.release()  # within the reads' own 10 s
        page.wait_for_function("() => !window.AnnotateDocs.store().partial")  # the read recovered and the page took it
        page.wait_for_timeout(500)
        assert page.locator("#round-confirm-sub").text_content() == note


def test_r2_d1_a_note_saved_with_its_answer_lost_then_a_second_press(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(40000)
        feedback(page)
        _box(page, 1).fill("Old words")
        _answer(page, 1, "words")
        _confirmed(page, 1)
        _box(page, 1).fill("A follow-up")  # goes with Send
        lost = Hold(page, "**/api/comments/question-1/reply*", answered=True, count=1)  # stored; its answer never comes
        _send_click(page)
        note = _send_done(page) or ""
        assert "Not sent: #1" in note, note
        lost.wait()
        assert _round_answers(directory) == [] and sends == []  # its card held back
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=40000)
        wait_sends(sends, 1)
        assert [r["text"] for r in _stored(directory, 1)["replies"]].count("A follow-up") == 1
        assert _round_answers(directory) == [(1, "Old words\n\nA follow-up")]


def test_r2_e1_the_shared_limit_runs_out_after_some_drafts_were_saved(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(60000)
        feedback(page)
        posts = _requests(page, "/decision")
        for n in (1, 3, 4):
            _box(page, n).fill(_words(n))
        Hold(page, re.compile(r"/api/comments/question-[34]/decision"))  # #1 saves; #3 gets no answer at all
        started = time.monotonic()
        _send_click(page)
        note = _send_done(page) or ""
        assert time.monotonic() - started < 30
        assert len(posts) == 2, posts  # #4 was not tried
        assert "Failed to send 2 items — try again. Not sent: #3, #4." in note, note
        wait_sends(sends, 1)
        assert _round_answers(directory) == [(1, _words(1))]
        page.locator("#round-cancel-btn").click()
        assert _box(page, 1).input_value() == "" and [_box(page, n).input_value() for n in (3, 4)] == [_words(3), _words(4)]


def test_r2_c1_another_tabs_answer_in_the_same_second_stays_pending_before_the_read_back(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _save(page, 2)
        held = Hold(page, "**/api/rounds/submit*", answered=True)  # the round is in; its answer is held
        _send_click(page)
        held.wait()
        store = json.loads((directory / "comments.json").read_text())
        card = store["anchors"]["d:q2"][0]
        # Another tab answers again in the same server second: a new answer (its own id), the same time.
        card["decision"] = {**{k: v for k, v in card["decision"].items() if k != "delivery_id"},
                            "id": "another-tab", "option_id": "later", "text": "Ship later", "round_pending": True}
        write_json(directory / "comments.json", store)
        _poll(page)  # this tab reads it
        page.wait_for_timeout(1000)
        reads = Hold(page, READS)  # the read-back waits
        held.release()
        assert _send_done(page) is None
        _away_and_back(page)  # the page shows what it last read, with the Send's answer on it
        d = _decision(page, 2)
        assert d["option_id"] == "later" and d.get("round_pending"), d
        reads.release()


@pytest.mark.parametrize("server", ["holds-a-copy", "older"])
def test_r2_t1_lines_the_server_held_back_are_not_sent(tmp_path, monkeypatch, server):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _save(page, 2)
        _save(page, 5)
        # As when the server holds another copy of a held card back; an older server names none (today's accounting).
        _change_reply(page, "**/api/rounds/submit*", lambda body: body.pop("held_ids", None) if server == "older" else body.update(held_ids=["question-5"]))
        note = _send_done_after_click(page)
        if server == "older":
            assert note is None
        else:
            assert note and "Failed to send 1 item — try again. Not sent: #5." in note, note


def test_r2_v1_held_cards_and_a_server_without_holds_stop_the_send(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        _change_reply(page, "**/api/capabilities*", lambda body: body.pop("held"))
        page.reload()  # the page reads its server's capabilities again
        ready(page)
        feedback(page)
        rounds = _requests(page, "/api/rounds/submit")
        _box(page, 1).fill(_words(1))
        _box(page, 3).fill(_words(3))
        _refuse(page, "**/api/comments/question-1/*")  # #1 is held
        note = _send_done_after_click(page) or ""
        assert note.startswith("Nothing was sent: this page’s server cannot hold back"), note
        page.wait_for_timeout(500)
        assert rounds == [] and sends == []


@pytest.mark.parametrize("server", ["older", "held-only", "receipt-ids"],
                         ids=["older-server", "server-with-holds-only", "server-with-receipt-ids"])
def test_r3b_line_ids_go_only_to_a_server_that_takes_them(tmp_path, monkeypatch, server):
    """Between an install and its restart, an older server hands out this page and refuses lines with an id
    (repair 3c: a test build had `held` without `receipt_ids`)."""
    ids = server == "receipt-ids"
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        if not ids:
            gone = ("held", "receipt_ids") if server == "older" else ("receipt_ids",)
            _change_reply(page, "**/api/capabilities*", lambda body: [body.pop(k, None) for k in gone])
            page.reload()  # the page reads its server's capabilities again
            ready(page)
        feedback(page)
        bodies = []

        def submit(route):
            bodies.append(json.loads(route.request.post_data or "{}"))
            if not ids and any("id" in line for line in bodies[-1].get("receipt") or []):  # as a server before 4f75558 answers
                return route.fulfill(status=400, body='{"error":"a receipt line needs cat and label (optional: answer, doc)"}')
            route.continue_()
        page.route("**/api/rounds/submit*", submit)
        _box(page, 1).fill(_words(1))
        assert _send_done_after_click(page) is None
        wait_sends(sends, 1)
        lines = bodies[0].get("receipt") or []
        assert len(bodies) == 1 and lines and all(("id" in line) == ids for line in lines), bodies
        assert (1, _words(1)) in _round_answers(directory)


def test_r2_c2_a_late_confirmation_never_covers_a_resolution_and_a_read_never_holds_an_edit(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        save = Hold(page, "**/api/comments/question-2/decision*", answered=True)
        _answer(page, 2, "choice")
        save.wait()  # the server has the answer; its reply waits
        _agent(base, "api/comments/question-2", {"status": "resolved_in_version", "resolved_in_version": "v1",
                                                 "resolution_anchor_id": "s:checks", "response_text": "Done."}, method="PUT")
        page.evaluate("() => window.AnnotateDocs.refreshStore()")  # a read lands while the save is on its way
        page.wait_for_function("() => window.AnnotateDocs.comments(true).find(c => c.id === 'question-2').status === 'resolved_in_version'")
        failing = Hold(page, READS, fail=True)  # from here only the confirmation decides what the card shows
        save.release()
        _confirmed(page, 2)
        for step in ("confirmed", "after an unchanged read"):
            c = page.evaluate("() => window.AnnotateDocs.comments(true).find(c => c.id === 'question-2')")
            d = c.get("decision") or {}
            assert c["status"] == "resolved_in_version" and d.get("option_id") == "now" and not d.get("pending"), (step, c["status"], d)
            failing.open = False
            _poll(page)  # unchanged since the read above: the page reuses what it kept of it
            _away_and_back(page)


def test_r2_c3_a_skipped_whole_store_read_is_read_again_for_any_part_of_the_page(tmp_path):
    from test_keep_drafts import _directory, _session
    from test_page_budget import _long_history

    directory = _directory(tmp_path)
    _long_history(directory, 2)  # older cards the page view leaves out
    with _session(tmp_path, directory) as (page, _base, _):
        gate = Gate(page, re.compile(r"comments\.json\?view=poll"))
        gate.mode = "hold"
        page.evaluate("() => window.AA.rail.setTab('history')")  # History asks for the whole store; Earlier feedback stays shut
        gate.wait(page)
        page.evaluate("() => window.AA.rail.setTab('feedback')")
        gate.mode = "fail"  # the reply's own read fails
        page.locator('#comment-list [data-reply-for="reply-card"]').fill("A reply")
        page.locator('#comment-list [data-action="reply"][data-id="reply-card"]').click()
        page.wait_for_function("() => (window.AnnotateDocs.comments().find(c => c.id === 'reply-card').replies || []).some(r => r.text === 'A reply')")
        gate.mode = "pass"
        gate.land()  # lands after the reply's confirmation: skipped
        page.wait_for_function("() => !window.AnnotateDocs.store().partial", timeout=5000)


def test_r2_n1_a_note_editor_stays_shut_while_its_save_is_on_its_way(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _note_on_answered(page)
        edit = Hold(page, re.compile(r"/api/comments/question-1/replies/"))
        _edit_note(page, "Note two")
        edit.wait()
        _away_and_back(page)  # a redraw while the edit is on its way
        _box(page, 1)
        assert _card(page, 1).locator("[data-note-edit]").count() == 0, "the editor stays shut"
        edit.release()
        page.wait_for_function("() => (window.AnnotateDocs.comments().find(c => c.id === 'question-1').replies || []).some(r => r.text === 'Note two')")
        page.wait_for_timeout(500)
        _away_and_back(page)
        _box(page, 1)
        assert not [k for k in _drafts(page) if k.startswith("note:")], _drafts(page)
        assert _card(page, 1).locator("[data-note-edit]").count() == 0


def _edit_answer_note(page, n, text):
    """Edit the note under #n's answer (Ship now + words) and save it."""
    card = _card(page, n)
    _box(page, n)  # opens the answered card
    card.locator('[data-note-action="edit"][data-key="decision"]').click()
    card.locator(f'[data-note-edit="question-{n}"][data-key="decision"]').fill(text)
    card.locator('[data-note-action="save"][data-key="decision"]').click()


def test_r2_fold_a_failed_answer_note_edit_leaves_the_card_open_with_its_text(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _save(page, 2)
        _confirmed(page, 2)
        save = Hold(page, "**/api/comments/question-2/decision*")
        _edit_answer_note(page, 2, "Edited note")
        save.wait()
        _away_and_back(page)  # a redraw while the edit is on its way
        for route, _ in save.held:
            route.abort("failed")
        save.held = []
        editor = _card(page, 2).locator('[data-note-edit="question-2"][data-key="decision"]')
        playwright.expect(editor).to_have_value("Edited note")
        assert "is-line" not in (_card(page, 2).get_attribute("class") or "")


def test_r2_fold_a_saved_answer_note_edit_keeps_open_a_card_with_an_unsent_comment(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _save(page, 2)
        _confirmed(page, 2)
        _box(page, 2).fill("A comment not sent yet")
        _edit_answer_note(page, 2, "Edited note")
        page.wait_for_function("() => /Edited note/.test(window.AnnotateDocs.comments().find(c => c.id === 'question-2').decision?.text || '')")
        _confirmed(page, 2)
        page.wait_for_timeout(500)
        assert "is-line" not in (_card(page, 2).get_attribute("class") or "")
        playwright.expect(_card(page, 2).locator('[data-decision-say-ta="question-2"]')).to_have_value("A comment not sent yet")


def test_r2_q1_an_object_and_an_array_are_different_questions(tmp_path, monkeypatch):
    directory = _page(tmp_path, changed={4: lambda r: dict(r, consequences={"now": {"when": "Friday"}})})
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        _box(page, 4).fill(_words(4))
        _publish(tmp_path, directory, base, "v2", changed={4: lambda r: dict(r, consequences={"now": [["when", "Friday"]]})})
        _poll(page)
        assert _send_done_after_click(page) is None
        wait_sends(sends, 1)
        v2 = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        answers = {a["comment_id"]: a["text"] for r in _rounds(directory) for a in r["answers"]}
        assert _words(4) in answers.get("question-4", "") and v2[4] not in answers, answers


def test_r2_a_note_delete_on_its_way_at_the_press_holds_its_card_if_it_fails(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.on("dialog", lambda dialog: dialog.accept())
        feedback(page)
        _note_on_answered(page)
        _box(page, 3).fill("Words three")
        delete = Hold(page, re.compile(r"/api/comments/question-1/replies/"))
        _box(page, 1)
        _card(page, 1).locator('[data-note-action="delete"]').last.click()
        delete.wait()
        _send_click(page)
        page.wait_for_timeout(500)
        for route, _ in delete.held:
            route.abort("failed")
        delete.held = []
        _send_done(page)
        wait_sends(sends, 1)
        assert _round_answers(directory) == [(3, "Words three")]
        assert "Note one" in _replies(page, 1)


# #40100: answered on v1, v2 published (the answer goes with it), then worked on again on the v1 page still open.
def _carried(tmp_path, page, directory, width, how):
    page.set_viewport_size({"width": width, "height": 960})
    page.set_default_timeout(15000)
    feedback(page)
    if how == "words":
        _card(page, 1).locator('[data-decision-say-ta="question-1"]').fill(_words(1))
    _answer(page, 1, how)
    page.wait_for_timeout(1000)
    _publish(tmp_path, directory, page.url.split("#")[0], "v2")
    _poll(page)
    _card(page, 2).click(position={"x": 60, "y": 8})  # another card; the open page keeps the answer in view
    page.wait_for_timeout(400)
    feedback(page)


def _sent_answers(directory):
    return [a["text"] for r in _rounds(directory) for a in r["answers"]]


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("how", ["choice", "words"])
def test_an_answer_changed_on_the_open_page_after_it_was_carried_goes_once(tmp_path, monkeypatch, width, how):
    directory = _page(tmp_path)
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, sends):
        _carried(tmp_path, page, directory, width, how)
        card = _card(page, 1)
        assert (_words(1) if how == "words" else "Ship now") in card.inner_text()
        card.locator('[data-action="open-card"]').click()
        if how == "words":
            card.locator('[data-note-action="edit"]').click()
            card.locator("[data-note-edit]").fill("Changed words")
            card.locator('[data-note-action="save"]').click()
        else:
            card.locator('[data-decision-action="change"]').click()
            card.locator('[data-decision-action="custom"][data-option-id="later"]').click()
        page.wait_for_timeout(1000)
        want = "Changed words" if how == "words" else "Ship later"
        assert want in card.inner_text() and page.locator("#send-count").text_content() == "1"
        _open_send(page, width)
        assert "1 answer." in page.locator("#round-confirm-sub").text_content()
        page.keyboard.press("Escape")
        assert _press_send(page, width) is None
        wait_sends(sends, 1)
        assert _sent_answers(directory) == [want]
        assert [c["decision"]["text"] for c in _store(directory) if c.get("number") == 1] == [want, want]
        page.reload(wait_until="networkidle")
        ready(page)
        feedback(page)
        newest = next(c["id"] for c in _store(directory) if c.get("number") == 1 and c["version"] == "v2")
        shown = page.locator(f'#comment-list [data-comment-id="{newest}"]').inner_text()
        assert want in shown and "Ship now" not in shown and _words(1) not in shown


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_a_note_deleted_on_the_open_page_after_it_was_carried_never_goes(tmp_path, monkeypatch, width):
    directory = _page(tmp_path)
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, sends):
        page.set_viewport_size({"width": width, "height": 960})
        feedback(page)
        _answer(page, 1, "choice")
        page.wait_for_timeout(800)
        card = _card(page, 1)
        card.locator('[data-action="open-card"]').click()
        card.locator('[data-decision-say-ta="question-1"]').fill("A note to delete")
        card.locator('[data-note-action="add"]').click()
        page.wait_for_timeout(800)
        _publish(tmp_path, directory, page.url.split("#")[0], "v2")
        _poll(page)
        page.once("dialog", lambda d: d.accept())
        card.locator('[data-note-action="delete"]').click()
        page.wait_for_timeout(1000)
        assert "A note to delete" not in (directory / "comments.json").read_text()
        assert "Ship now" in card.inner_text()  # the choice stays on the card in view
        assert _press_send(page, width) is None
        assert _sent_answers(directory) == ["Ship now"]
