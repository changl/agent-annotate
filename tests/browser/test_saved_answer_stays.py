"""em5q: a saved answer stays on screen, words and all, whatever the store reads do.

Chang typed a comment with a choice, saved, and the card came back
unanswered and empty when the store read after the save failed (FLD,
2026-12-23): the page put back its older copy of the card. Here the reads
after a save fail, an older read lands after it, words are typed while it is
on its way, and Send runs while its read-back fails.
"""

import json
import socket
from contextlib import contextmanager

import pytest
from test_keep_drafts import (
    REPLY,
    SAY,
    SLOW_POSTS,
    _agent,
    _directory,
    _drafts,
    _loaded,
    _poll,
    _reply,
    _say,
    _start,
    _stop,
)

playwright = pytest.importorskip("playwright.sync_api")

from single_page import CHROME, feedback  # noqa: E402

from agent_annotate.categories import publish_plan_revision  # noqa: E402

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

# Store reads the test can fail or hold back; saves go through untouched.
READS = r"""() => {
    const real = window.fetch;
    const c = window.__reads = { fail: false, failAfterSave: false, holdNext: false, release: null, saved: 0, failed: 0 };
    window.fetch = async (u, o) => {
        const url = String(u);
        if (o && o.method && o.method !== 'GET') {
            const r = await real(u, o);
            if (/\/api\/comments\//.test(url)) { c.saved++; if (c.failAfterSave) c.fail = true; }
            return r;
        }
        if (!/comments\.json/.test(url.split('?')[0])) return real(u, o);
        if (c.holdNext) {
            c.holdNext = false;
            const r = await real(u, o);  // answered now, before the save
            const body = await r.text();
            await new Promise(go => { c.release = go; });
            return new Response(r.status === 304 ? null : body, { status: r.status, headers: r.headers });
        }
        if (c.fail) { c.failed++; throw new TypeError('store read failed'); }
        return real(u, o);
    };
}"""
CARD = "#comment-list [data-comment-id='question-11']"
SHOWN = """() => {
    const c = window.AnnotateDocs.comments().find(c => c.id === 'question-11'), d = c.decision || {};
    const doc = document.getElementById('content-frame').contentDocument.querySelector('[data-strip-item="question-11"]');
    return { text: d.text || '', option: d.option_id || null, pending: !!d.pending, later: !!c.answer_later,
             transport: ['delivery', 'monitor_count', 'monitor_owner'].filter(k => k in c),
             section: document.querySelector("#comment-list [data-comment-id='question-11']")?.closest('[data-section]')?.dataset.section || null,
             doc: !!doc && (doc.matches('.annotate-answered') || !!doc.querySelector('.annotate-answered')) };
}"""


@contextmanager
def _session(tmp_path, directory, width=1440):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = _start(tmp_path, directory, port)
    base = f"http://127.0.0.1:{port}/"
    try:
        with playwright.sync_playwright() as runner:
            browser = runner.chromium.launch(executable_path=str(CHROME), headless=True)
            phone = width < 600
            context = browser.new_context(viewport={"width": width, "height": 844 if phone else 960},
                                          is_mobile=phone, has_touch=phone)
            page = context.new_page()
            page.set_default_timeout(8000)
            page.goto(base + "#view=review", wait_until="networkidle")
            _loaded(page)
            yield page, base
            browser.close()
    finally:
        _stop(server)


def _shown(page):
    return page.evaluate(SHOWN)


def _newer_store(page, base, note):
    """The agent writes, and a poll brings it: the page now holds a newer store than it shows."""
    _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": note, "version": "v1"}]})
    _poll(page)


def _away_and_back(page):
    """Another tab and back, as app.js switches them: the page shows the store as the last read left it, unread."""
    page.evaluate("async () => { window.AnnotateDocs.park(); await window.AnnotateDocs.activate('review', null, true); }")
    feedback(page)


def _plans_and_back(page):
    """The Plans tab and back to Review, as the reviewer switches them."""
    page.evaluate("() => window.AA.go({view: 'plans', plan: 'alpha'})")
    playwright.expect(page.frame_locator("#content-frame").locator("h1")).to_have_text("Alpha")
    page.evaluate("() => window.AA.go({view: 'review'})")
    page.frame_locator("#content-frame").locator('[data-anchor-id="s:checks"]').wait_for(state="attached")
    feedback(page)


def _with_plan(tmp_path):
    directory = _directory(tmp_path)
    publish_plan_revision(directory, "alpha", "<h1>Alpha</h1><p>A plan.</p>", title="Alpha")
    return directory


def _answer(page, how):
    card = page.locator(CARD)
    if how == "choice":
        card.locator('[data-decision-action="custom"]').first.click()
    else:
        card.locator('[data-note-action="add"]').click()


def _saved(page, text):
    page.wait_for_function("""t => { const d = window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision || {};
        return window.__reads.saved > 0 && !d.pending && (d.text || '').includes(t); }""", arg=text)


def _assert_answered(page, how, step):
    shown = _shown(page)
    assert SAY in shown["text"], step
    assert not shown["pending"], step
    assert shown["option"] == ("now" if how == "choice" else None), step
    assert shown["transport"] == [], step  # the call's delivery fields never land on the card
    assert shown["section"] == "ready" and shown["doc"], step  # rail and document agree


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("how", ["choice", "words"])
def test_a_saved_answer_stays_when_the_reads_after_it_fail(tmp_path, width, how):
    directory = _with_plan(tmp_path)
    with _session(tmp_path, directory, width) as (page, base):
        page.evaluate(READS)
        _newer_store(page, base, "Agent note before the answer.")
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate("() => { window.__reads.failAfterSave = true; }")
        _answer(page, how)
        _saved(page, SAY)
        page.wait_for_function("() => window.__reads.failed > 0")
        page.wait_for_timeout(300)
        _assert_answered(page, how, "after the save, its read failed")
        assert _say(page).count() == 0 or _say(page).input_value() == ""
        assert "say:question-11" not in _drafts(page)
        _poll(page, 2)
        _assert_answered(page, how, "after polls whose reads failed")
        _away_and_back(page)
        _assert_answered(page, how, "after a document switch")
        _plans_and_back(page)
        _assert_answered(page, how, "after Plans and back")
        # A reload while the reads still fail, then the reads come back (B3).
        page.route("**/comments.json*", lambda route: route.abort())
        page.reload(wait_until="domcontentloaded")
        page.locator("#comment-list [role=status]", has_text="Feedback is still loading").wait_for(state="attached")
        page.unroute("**/comments.json*")
        _poll(page, 2)
        page.locator(CARD).wait_for(state="attached")
        feedback(page)
        page.evaluate(READS)
        _assert_answered(page, how, "after a reload while the reads failed")


def test_a_read_asked_before_the_save_never_brings_the_old_card_back(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(READS)
        _newer_store(page, base, "Agent note before the answer.")
        feedback(page)
        _say(page).fill(SAY)
        # A poll's store read, answered before the save and held back until after it.
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "Agent note during the answer.", "version": "v1"}]})
        page.evaluate("() => { window.__reads.holdNext = true; document.dispatchEvent(new Event('visibilitychange')); }")
        page.wait_for_function("() => !!window.__reads.release")
        page.evaluate("() => { window.__reads.failAfterSave = true; }")
        _answer(page, "choice")
        _saved(page, SAY)
        page.evaluate("() => window.__reads.release()")
        page.wait_for_timeout(500)
        _away_and_back(page)
        _assert_answered(page, "choice", "after the older read landed")


@pytest.mark.parametrize("where", ["rail", "document"])
@pytest.mark.parametrize("how", ["choice", "words"])
def test_words_typed_while_the_answer_is_on_its_way_stay(tmp_path, how, where):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(READS)
        feedback(page)
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/(decision|reply)", 1500, "ok"])
        _say(page).fill(SAY)
        _answer(page, how)
        page.wait_for_timeout(200)
        box = _say(page).first if where == "rail" else \
            page.frame_locator("#content-frame").locator('[data-strip-item="question-11"] textarea').first
        box.click()
        box.press("End")
        box.press_sequentially(" and one more thing")
        _reply(page).fill(REPLY)  # another card, meanwhile
        page.wait_for_function("t => (window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision || {}).text?.includes(t)"
                               " && !window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision.pending", arg=SAY)
        page.wait_for_timeout(500)
        assert "one more thing" not in _shown(page)["text"]
        assert _drafts(page).get("say:question-11") == "and one more thing"
        assert _say(page).first.input_value() == "and one more thing"
        assert _reply(page).input_value() == REPLY
        assert _drafts(page).get("reply-card") == REPLY


def test_send_with_a_typed_answer_goes_out_once_when_the_read_after_fails(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(READS)
        _newer_store(page, base, "Agent note before the Send.")
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate("() => { window.__reads.failAfterSave = true; }")
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        page.wait_for_timeout(500)
        rounds = [json.loads(line) for line in (directory / "rounds.ndjson").read_text().splitlines()] \
            if (directory / "rounds.ndjson").exists() else []
        assert len(rounds) == 1 and SAY in json.dumps(rounds[0]["answers"])
        card = json.loads((directory / "comments.json").read_text())["anchors"]["d:q11"][0]
        assert SAY in card["decision"]["text"] and not card["decision"].get("round_pending")
        assert SAY in _shown(page)["text"]
        # Send again: nothing goes out twice, and the agent got the words exactly once.
        if page.locator("#send-btn").is_enabled():
            _send_again(page)
        rounds = [json.loads(line) for line in (directory / "rounds.ndjson").read_text().splitlines()]
        assert len(rounds) == 1 and json.dumps(rounds[0]["answers"]).count(SAY) == 1
        bus = tmp_path / "bus" / "items-model.ndjson"
        assert [json.loads(line)["event"] for line in bus.read_text().splitlines()].count("session_push") == 1


def _send_again(page):
    page.locator("#send-btn").click()
    if page.locator("#round-submit-btn").is_enabled():
        page.locator("#round-submit-btn").click()
    page.wait_for_timeout(1000)


def test_answer_later_and_an_edit_stay_when_the_read_after_fails(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(READS)
        _newer_store(page, base, "Agent note before setting it aside.")
        feedback(page)
        page.evaluate("() => { window.__reads.failAfterSave = true; }")
        page.locator(CARD).locator('[data-decision-action="later"]').click()
        page.wait_for_function("() => window.__reads.saved === 1 && window.__reads.failed > 0")
        page.wait_for_timeout(300)
        page.locator('#comment-list [data-section-toggle="later"]').click()  # the section starts folded
        assert _shown(page)["later"] and _shown(page)["section"] == "later"

        card = page.locator("#comment-list [data-comment-id='reply-card']")
        card.locator('[data-action="menu"]').click()
        card.locator('[data-action="edit"]').click()
        page.locator("#comment-list .edit-ta").fill("Did both builds pass on both machines?")
        page.locator('#comment-list [data-action="edit-save"]').click()
        page.wait_for_function("() => window.__reads.saved === 2")
        page.wait_for_timeout(500)
        text = page.evaluate("() => window.AnnotateDocs.comments().find(c => c.id === 'reply-card').text")
        assert text == "Did both builds pass on both machines?"
        assert "on both machines?" in page.locator("#comment-list [data-comment-id='reply-card']").inner_text()
