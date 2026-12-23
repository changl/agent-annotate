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


def _page(tmp_path):
    directory = tmp_path / "review"
    cards = _cards()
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
            && /newer version|Failed|Nothing/.test(document.getElementById('round-confirm-sub').textContent))""", timeout=40000)
    return page.evaluate("() => document.querySelector('#round-confirm-backdrop.vis') ? document.getElementById('round-confirm-sub').textContent : null")


class Hold:
    """Real requests matching `glob`, held open in the browser until released. `answered`: the
    server gets each one at once and only its answer is held; otherwise the server gets it on release."""

    def __init__(self, page, glob, answered=False, fail=False, count=None):
        self.page, self.glob, self.answered, self.fail, self.count = page, glob, answered, fail, count
        self.held, self.taken, self.open = [], 0, True
        page.route(glob, self._take)

    def _take(self, route):
        if not self.open or (self.count is not None and self.taken >= self.count):
            return route.fallback()
        self.taken += 1
        if self.fail:
            return route.abort("failed")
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
                           " || /Failed/.test(document.getElementById('round-confirm-sub').textContent)", timeout=40000)
    return page.evaluate("() => document.querySelector('#round-confirm-backdrop.vis') ? document.getElementById('round-confirm-sub').textContent : null")


def _round_answers(directory):
    return [(a.get("number"), a["text"]) for r in _rounds(directory) for a in r["answers"]]


def test_b3_send_takes_the_drafts_at_the_press(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        feedback(page)
        _box(page, 1).fill("Words one")
        reads = Hold(page, READS)
        _send_click(page)
        reads.wait()
        # Typed after the press: the next Send's.
        _box(page, 1).fill("Words one and more")
        _box(page, 3).fill("Words three")
        reads.release()
        assert _send_done(page) is None
        wait_sends(sends, 1)
        assert _round_answers(directory) == [(1, "Words one")]
        assert _box(page, 1).input_value() == "Words one and more"
        assert _box(page, 3).input_value() == "Words three"
        drafts = _drafts(page)
        assert drafts.get("say:question-1") == "Words one and more" and drafts.get("say:question-3") == "Words three"
        assert _stored(directory, 1)["decision"]["text"] == "Words one"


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
        Hold(page, "**/api/comments/question-1/*", fail=True)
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
        reads.release(newest_first=True)  # the read-back first, then the reads abandoned before the round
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
        while "answered" not in times:
            page.wait_for_timeout(50)
        # An unrelated save, confirmed while the read-back is on its way (the dialog may still be open).
        _card(page, 5).locator('[data-decision-action="custom"][data-option-id="now"]').dispatch_event("click")
        page.wait_for_function("() => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-5').decision; return d && !d.pending; }")
        assert saves
        reads.release()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=40000)
        page.wait_for_timeout(1500)
        assert _sent_state(page, 2) == {"pending": False, "section": "waiting"}
        assert _sent_state(page, 5)["pending"]


def test_p3_earlier_feedback_draws_when_two_saves_overtake_its_reads(tmp_path):
    from test_keep_drafts import _directory, _session
    from test_page_budget import _long_history

    directory = _directory(tmp_path)
    _long_history(directory, 2)  # older cards the page view leaves out: Earlier feedback reads the whole store
    with _session(tmp_path, directory) as (page, _base, _):
        full = Hold(page, re.compile(r"comments\.json\?view=poll"), answered=True, count=2)
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        box = page.locator('#comment-list [data-decision-say-ta="question-11"]').first
        for i in range(2):  # an answer, then a note on it: two saves, each confirmed while a whole-store read is out
            full.wait()
            if i:
                page.locator('#comment-list [data-comment-id="question-11"] [data-action="open-card"]').click()
            box.fill(f"Earlier test words {i}")
            page.locator('#comment-list [data-comment-id="question-11"] [data-note-action="add"]').click()
            page.wait_for_function("""t => (window.AnnotateDocs.comments().find(c => c.id === 'question-11').replies || [])
                .some(r => (r.text || '').includes(t))""", arg=f"Earlier test words {i}")
            route, response = full.held.pop()
            route.fulfill(response=response)  # lands after the save: skipped
        assert full.taken == 2
        page.wait_for_timeout(3000)
        body = page.locator("#sec-body-earlier")
        assert "Loading earlier feedback" not in body.inner_text()
        assert body.locator("[data-comment-id]").count() > 0
