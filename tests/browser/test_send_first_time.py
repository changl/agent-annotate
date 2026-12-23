"""em5q repair 1 and #40059: Send works the first time, and saved words are never cut or lost.

Chang (FLD #40059, 2026-12-23): "it's often taking me 2-3+ tries before it
actually sends". Before each Send the page re-read the whole store with a 10 s
limit and gave up when it was slow; a newer version paused it; a Send request
that stalled or lost its answer said it failed. Here the read before Send is
slow, a version is published, the request stalls, its answer is lost, and every
try fails, and saves, edits and notes overlap with the reads and with Send.
Each case counts the rounds and outbox events and checks the exact words.
"""

import json

import pytest
from single_page import feedback
from test_keep_drafts import (
    REPLY,
    SAY,
    SLOW_POSTS,
    _agent,
    _directory,
    _drafts,
    _poll,
    _publish_v2,
    _reply,
    _say,
)
from test_page_budget import _long_history
from test_saved_answer_stays import CARD, _answer, _away_and_back, _session
from test_send_after_update import publish_next

playwright = pytest.importorskip("playwright.sync_api")

# The page's own requests, as a bad connection treats them. Reads: delayed (`readMs`), failed
# (`failReads`), or the first whole-store read held until `release()`. Round submits: the
# first one stalls until the page's time limit ends it ('stall'), loses its answer after the
# server recorded it ('lose'), or every one fails ('fail').
NET = r"""() => {
    const real = window.__realFetch || (window.__realFetch = window.fetch);
    const n = window.__net = { readMs: 0, failReads: false, holdFull: false, release: null, round: null, rounds: 0 };
    const aborted = (o) => new Promise((_, no) => o.signal && o.signal.addEventListener('abort', () => no(o.signal.reason)));
    window.fetch = async (u, o) => {
        const url = String(u), method = (o && o.method) || 'GET';
        if (/rounds\/submit|push-session/.test(url)) {  // a Send's own request, round or push
            n.rounds++;
            if (n.round === 'fail') throw new TypeError('connection lost');
            if (n.round === 'stall' && n.rounds === 1) return aborted(o);
            const r = await real(u, o);
            if (n.round === 'lose' && n.rounds === 1) throw new TypeError('answer lost');
            return r;
        }
        if (method !== 'GET' || !/comments\.json/.test(url.split('?')[0])) return real(u, o);
        if (n.holdFull && /view=poll/.test(url)) {
            n.holdFull = false;
            const r = await real(u, o), body = await r.text();
            await new Promise(go => { n.release = go; });
            return new Response(r.status === 304 ? null : body, { status: r.status, headers: r.headers });
        }
        if (n.readMs) await new Promise(r => setTimeout(r, n.readMs));
        if (n.failReads) throw new TypeError('store read failed');
        return real(u, o);
    };
}"""
QUESTION = "() => window.AnnotateDocs.comments().find(c => c.id === 'question-11')"


def _store(directory):
    return json.loads((directory / "comments.json").read_text())


def _q11(directory):
    return _store(directory)["anchors"]["d:q11"][0]


def _rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def _outbox(tmp_path):
    path = tmp_path / "bus" / "items-model.ndjson"
    events = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    return [e for e in events if e.get("event") == "session_push"]


def _posts(page):
    posts = []
    page.on("request", lambda r: posts.append(r.url.split("/api/")[-1].split("?")[0])
            if "/api/" in r.url and r.method in ("POST", "PUT") else None)
    return posts


def _saved(page):
    page.wait_for_function(f"() => {{ const d = ({QUESTION})().decision; return !!d && !d.pending; }}")


def _opened(page):
    """The answered card, opened once the save's own read and redraw are done."""
    page.wait_for_timeout(800)
    card = page.locator(CARD)
    if card.locator('[data-action="open-card"]').count():
        card.locator('[data-action="open-card"]').click()
    card.locator('[data-note-action="edit"][data-key="decision"]').wait_for()
    return card


def _send(page):
    page.locator("#send-btn").click()
    page.locator("#round-submit-btn").click()


def _sent(page, timeout=12000):
    page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=timeout)


def _answers(directory):
    return [a for r in _rounds(directory) for a in r.get("answers", []) if a.get("comment_id") == "question-11"]


def _once(directory, tmp_path, words):
    """One round, one outbox event, and the reviewer's exact words in it, once."""
    rounds = _rounds(directory)
    assert len(rounds) == 1 and len(_outbox(tmp_path)) == 1, (rounds, _outbox(tmp_path))
    assert json.dumps(rounds[0]["answers"]).count(words) == 1
    assert not _q11(directory)["decision"].get("round_pending")


# ── A1: what a save clears ─────────────────────────────────────────────────
def test_words_changed_while_the_answer_is_on_its_way_stay_whole(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/decision", 1500, "ok"])
        _say(page).fill("Deploy stage")
        _answer(page, "words")
        page.wait_for_timeout(200)
        _say(page).first.fill("Deploy stages only")
        _saved(page)
        page.wait_for_timeout(300)
        assert "Deploy stage" == page.evaluate(f"() => ({QUESTION})().decision.text")
        assert _drafts(page).get("say:question-11") == "Deploy stages only"
        assert _say(page).first.input_value() == "Deploy stages only"


def test_editing_a_saved_answer_never_takes_from_the_add_note_box(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill("First words")
        _answer(page, "words")
        _saved(page)
        card = _opened(page)
        _say(page).first.fill("Unsent note")
        card.locator('[data-note-action="edit"][data-key="decision"]').click()
        card.locator('[data-note-edit="question-11"][data-key="decision"]').fill("First words, edited")
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/decision", 1500, "ok"])
        card.locator('[data-note-action="save"][data-key="decision"]').click()
        page.wait_for_timeout(200)
        box = _say(page).first
        box.click()
        box.press("End")
        box.press_sequentially(" more")
        page.wait_for_function(f"() => {{ const d = ({QUESTION})().decision; return d.text === 'First words, edited' && !d.pending; }}")
        page.wait_for_timeout(300)
        assert _drafts(page).get("say:question-11") == "Unsent note more"


# ── A2, A3: where a confirmed card goes ────────────────────────────────────
def test_a_card_the_agent_moved_is_never_shown_twice_after_a_save(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _agent(base, "api/comments/question-11", {"anchor_id": "s:checks"}, method="PUT")
        _poll(page)  # the page now holds the moved card, still showing the old place
        _say(page).fill(SAY)
        page.evaluate("() => { window.__net.failReads = true; }")
        _answer(page, "words")
        _saved(page)
        page.wait_for_timeout(300)
        _away_and_back(page)
        ids = page.evaluate("() => window.AnnotateDocs.comments().filter(c => c.id === 'question-11').map(c => c.anchor_id)")
        assert ids == ["s:checks"], ids
        assert SAY in page.evaluate(f"() => ({QUESTION})().decision.text")


def test_two_notes_whose_answers_cross_both_stay(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        # The first reply's answer comes back after the second's.
        page.evaluate("""() => {
            const inner = window.fetch; let first = true;
            window.fetch = async (u, o) => {
                const late = first && /reply-card\\/reply/.test(String(u)) && o && o.method === 'POST';
                if (late) first = false;
                const r = await inner(u, o);
                if (late) await new Promise(go => setTimeout(go, 1500));
                return r;
            };
        }""")
        page.evaluate("() => { window.__net.failReads = true; }")
        for text in ("First reply", "Second reply"):
            _reply(page).fill(text)
            page.locator('[data-action="reply"][data-id="reply-card"]').click()
            page.wait_for_timeout(300)
        page.wait_for_function("() => !document.querySelector('#comment-list .thread-reply.is-pending')")
        page.wait_for_timeout(300)
        shown = page.evaluate("() => window.AnnotateDocs.comments().find(c => c.id === 'reply-card').replies.map(r => r.text)")
        assert "First reply" in shown and "Second reply" in shown, shown


# ── A4: a save never stops a read from counting ────────────────────────────
def test_after_a_send_whose_read_back_failed_the_next_good_read_shows_it(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _say(page).fill(SAY)
        _answer(page, "words")
        _saved(page)
        page.evaluate("() => { window.__net.readMs = 1500; window.__net.failReads = true; }")
        _send(page)
        page.wait_for_function("() => window.__net.rounds === 1")
        # Another save while the Send reads the page back.
        page.evaluate("""() => { const ta = document.querySelector('#comment-list [data-reply-for="reply-card"]');
            ta.value = 'Reply during the read-back'; ta.dispatchEvent(new Event('input', { bubbles: true }));
            document.querySelector('[data-action="reply"][data-id="reply-card"]').click(); }""")
        _sent(page)
        page.evaluate("() => { window.__net.readMs = 0; window.__net.failReads = false; }")
        _poll(page, 2)
        # The answer shows as sent (the reply made meanwhile is the next Send's).
        assert not page.evaluate(f"() => ({QUESTION})().decision.round_pending")


def test_earlier_feedback_overtaken_by_a_save_still_draws(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 40)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        page.evaluate("() => { window.__net.holdFull = true; }")
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function("() => !!window.__net.release")
        page.evaluate("() => { window.__net.failReads = true; }")
        _say(page).fill(SAY)
        _answer(page, "words")
        _saved(page)
        page.evaluate("() => window.__net.release()")
        page.wait_for_function("() => !document.querySelector('#comment-list section[data-section=earlier] [role=status]')"
                               " && document.querySelectorAll('#comment-list section[data-section=earlier] .citem').length > 0")
        assert SAY in page.evaluate(f"() => ({QUESTION})().decision.text")


# ── A5, B1: Send and the saves around it ───────────────────────────────────
def test_words_typed_during_send_are_the_next_sends_and_this_one_succeeds(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/decision", 1500, "ok"])
        _send(page)
        page.wait_for_timeout(300)
        page.evaluate("""() => { const ta = document.querySelector('#comment-list [data-decision-say-ta="question-11"]');
            ta.value = ta.value + ' and also this'; ta.dispatchEvent(new Event('input', { bubbles: true })); }""")
        _sent(page)
        _once(directory, tmp_path, SAY)
        assert _drafts(page).get("say:question-11") == "and also this"


@pytest.mark.parametrize("how", ["words", "choice"])
def test_send_pressed_while_an_answer_is_saving_sends_it_once(tmp_path, how):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        posts = _posts(page)
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/decision", 1500, "ok"])
        _say(page).fill(SAY)
        _answer(page, how)
        page.wait_for_timeout(100)
        _send(page)
        _sent(page)
        page.wait_for_timeout(300)
        assert [p for p in posts if "question-11" in p] == ["comments/question-11/decision"]
        _once(directory, tmp_path, SAY)
        # A second Send has nothing to send again.
        assert page.locator("#send-btn").is_disabled() or page.locator("#send-count").inner_text() == "0"
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1


# ── B2: words typed after Save in an edit box ──────────────────────────────
def test_an_edit_keeps_words_typed_after_save(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        card = page.locator("#comment-list [data-comment-id='reply-card']")
        card.locator('[data-action="menu"]').click()
        card.locator('[data-action="edit"]').click()
        box = page.locator("#comment-list .edit-ta")
        box.fill("Did both builds pass?")
        page.evaluate(SLOW_POSTS, [r"/api/comments/reply-card(\?|$)", 1500, "ok"])
        page.locator('#comment-list [data-action="edit-save"]').click()
        box.press("End")
        box.press_sequentially(" On both machines?")
        page.wait_for_timeout(2500)
        assert _store(directory)["anchors"]["s:checks:p1"][0]["text"] == "Did both builds pass?"
        assert page.locator("#comment-list .edit-ta").input_value() == "Did both builds pass? On both machines?"


def test_a_note_edit_keeps_words_typed_after_save(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill("First words")
        _answer(page, "words")
        _saved(page)
        card = _opened(page)
        card.locator('[data-note-action="edit"][data-key="decision"]').click()
        box = card.locator('[data-note-edit="question-11"][data-key="decision"]')
        box.fill("Second words")
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/decision", 1500, "ok"])
        card.locator('[data-note-action="save"][data-key="decision"]').click()
        box.press("End")
        box.press_sequentially(" and third")
        page.wait_for_function(f"() => {{ const d = ({QUESTION})().decision; return d.text === 'Second words' && !d.pending; }}")
        page.wait_for_timeout(300)
        assert card.locator('[data-note-edit="question-11"][data-key="decision"]').input_value() == "Second words and third"


# ── B3: a reload while the reads fail ──────────────────────────────────────
def test_a_reload_while_reads_fail_shows_the_page_once_a_read_comes(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill(SAY)
        _answer(page, "words")
        _saved(page)
        _reply(page).fill(REPLY)
        page.wait_for_timeout(300)
        page.route("**/comments.json*", lambda route: route.abort())
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        said = page.locator("#comment-list [role=status]", has_text="Feedback is still loading").count()
        page.unroute("**/comments.json*")
        _poll(page, 2)
        page.wait_for_timeout(500)
        shown = page.evaluate(f"() => (({QUESTION})() || {{}}).decision?.text || null")
        assert shown and SAY in shown, "the first good read must show the saved answer"
        playwright.expect(_reply(page)).to_have_value(REPLY)  # drawn once the first good read lands
        assert said == 1, "while the reads fail the rail says feedback is loading"


# Found while making B3 steady: typing into a rail box whose card sits in a folded section.
# The box's focus jumps the document there; opening the fold moved focus to the section's
# heading in the document, so what he typed went nowhere.
def test_typing_in_a_rail_box_whose_section_is_folded_stays_in_the_box(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill(SAY)
        _answer(page, "words")
        _saved(page)
        frame = page.frame_locator("#content-frame")
        frame.locator(".annotate-sfold-bar").first.wait_for(state="attached")
        page.wait_for_timeout(800)  # the save's redraw is done
        _reply(page).click()
        page.keyboard.type(REPLY)
        page.wait_for_timeout(300)
        assert page.evaluate("() => document.activeElement.dataset.replyFor") == "reply-card"
        assert _reply(page).input_value() == REPLY
        assert REPLY in json.dumps(page.evaluate("() => ({...localStorage})"))


# ── D1-D3: Send goes out the first time ────────────────────────────────────
def test_send_goes_out_when_the_read_before_it_is_too_slow(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate("() => { window.__net.readMs = 12000; }")  # past the page's own 10 s limit
        _send(page)
        _sent(page, timeout=20000)
        _once(directory, tmp_path, SAY)


@pytest.mark.parametrize("when", ["before-the-summary", "with-the-summary-open", "card-gone"])
def test_a_newer_version_never_stops_a_send(tmp_path, when):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill(SAY)
        if when == "before-the-summary":
            _publish_v2(tmp_path, directory)
            _poll(page)
            page.locator("#send-btn").click()
        elif when == "card-gone":  # the new version no longer asks the question he typed on
            page.locator("#send-btn").click()
            publish_next(tmp_path, directory, base, keep=False)
        else:
            page.locator("#send-btn").click()
            _publish_v2(tmp_path, directory)
        page.locator("#round-submit-btn").click()
        _sent(page)
        rounds = _rounds(directory)
        assert len(rounds) == 1 and rounds[0]["version"] == "v1"
        assert SAY in json.dumps(rounds[0]["answers"]) and len(_outbox(tmp_path)) == 1
        assert page.evaluate("() => document.querySelector('#content-frame').dataset.version") == "v1"


@pytest.mark.parametrize("trouble", ["stall", "lose"])
def test_a_send_that_stalls_or_loses_its_answer_is_tried_again_and_goes_once(tmp_path, trouble):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate("t => { window.__net.round = t; }", trouble)
        _send(page)
        _sent(page, timeout=25000)
        assert page.evaluate("() => window.__net.rounds") == 2
        _once(directory, tmp_path, SAY)
        assert "Failed" not in page.locator("#send-note").inner_text()


def test_when_every_try_fails_it_says_so_and_keeps_everything(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate("() => { window.__net.round = 'fail'; }")
        _send(page)
        playwright.expect(page.locator("#round-confirm-sub")).to_have_text("Failed to submit — try again.", timeout=10000)
        assert page.evaluate("() => window.__net.rounds") == 3
        assert page.locator("#round-submit-btn").is_enabled()
        assert _rounds(directory) == [] and _outbox(tmp_path) == []
        assert SAY in _q11(directory)["decision"]["text"] and _q11(directory)["decision"]["round_pending"]
        page.evaluate("() => { window.__net.round = null; }")
        page.locator("#round-submit-btn").click()
        _sent(page)
        _once(directory, tmp_path, SAY)
