"""em5q repair 2, part F: the second review's findings on Send and saves (FLD #40059).

Each test names the finding it covers. Counts are exact: recorded rounds, durable
outbox entries, replies and revisions, and the answer field as stored.
"""

import json
import urllib.request

import pytest
from single_page import browser_page, feedback, go
from test_fix_ui_findings import findings, open_finding  # noqa: F401
from test_keep_drafts import REPLY, SAY, SLOW_POSTS, _agent, _directory, _drafts, _reply, _say
from test_saved_answer_stays import CARD, _answer, _session, _with_plan
from test_send_after_update import publish_next
from test_send_first_time import NET, _outbox, _q11, _rounds, _send, _sent, _store
from test_single_page_acceptance import workspace  # noqa: F401

playwright = pytest.importorskip("playwright.sync_api")

QUESTION = "() => window.AnnotateDocs.comments().find(c => c.id === 'question-11')"
SAVED = f"() => {{ const d = ({QUESTION})().decision; return !!d && !d.pending; }}"


def _as_reviewer(base, path, body):
    """A save made by the reviewer elsewhere (another device): the page on screen does not know of it."""
    request = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


def _answer_words(page, words=SAY):
    _say(page).fill(words)
    _answer(page, "words")
    page.wait_for_function(SAVED)
    page.wait_for_timeout(400)


# ── F1, F12: a retry after a recorded round, with a new save in between ────
def test_a_retry_gets_the_recorded_round_and_a_save_made_between_stays_pending(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _answer_words(page)
        # The first try reaches the server and is recorded; its answer is lost. Before the page
        # tries again he saves B (a reply on another card).
        page.evaluate("""() => {
            const real = window.fetch; window.__bodies = [];
            window.fetch = async (u, o) => {
                if (!/rounds\\/submit/.test(String(u))) return real(u, o);
                window.__bodies.push(JSON.parse(o.body));
                const r = await real(u, o);
                if (window.__bodies.length === 1) {
                    await real('./api/comments/reply-card/reply', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ text: 'B, saved between the tries' }) });
                    throw new TypeError('answer lost');
                }
                return r;
            };
        }""")
        _send(page)
        _sent(page, timeout=25000)
        bodies = page.evaluate("() => window.__bodies")
        assert len(bodies) == 2 and bodies[0]["send_id"] == bodies[1]["send_id"]
        rounds = _rounds(directory)
        assert len(rounds) == 1, rounds
        assert [a["text"] for a in rounds[0]["answers"] if a["comment_id"] == "question-11"] == [SAY]
        assert "B, saved between the tries" not in json.dumps(rounds[0]["answers"])
        assert len(_outbox(tmp_path)) == 1
        b = _store(directory)["anchors"]["s:checks:p1"][0]
        assert any(r["text"] == "B, saved between the tries" and not r.get("sent_at") for r in b["replies"])
        assert "Failed" not in page.locator("#send-note").inner_text()


# ── F2: a reworded question in a newer version ─────────────────────────────
def test_words_on_a_question_reworded_in_a_newer_version_go_to_the_card_he_saw(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill(SAY)
        source = tmp_path / "review.md"
        assert "When should we release?" in source.read_text()
        source.write_text(source.read_text().replace("When should we release?", "Which release channel should we use?"))
        publish_next(tmp_path, directory, base, True)  # v2 reissues #11, reworded
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        playwright.expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")
        page.locator("#aa-fresh").click()
        page.wait_for_function("() => document.querySelector('#content-frame').dataset.version === 'v2'")
        _send(page)
        _sent(page)
        cards = [c for items in _store(directory)["anchors"].values() for c in items if c.get("number") == 11]
        newer = [c for c in cards if c.get("version") == "v2"]
        assert newer and "Which release channel" in json.dumps(newer[0]["decision_request"])
        assert all(SAY not in json.dumps(c) for c in newer), newer
        seen = next(c for c in cards if c["id"] == "question-11")
        assert seen["decision"]["text"] == SAY and not seen.get("decision_history"), seen["decision"]
        answers = [a for r in _rounds(directory) for a in r["answers"] if a.get("number") == 11]
        assert [(a["comment_id"], a["text"]) for a in answers] == [("question-11", SAY)], answers


# ── F3: what a save clears, and where ──────────────────────────────────────
def test_editing_a_saved_answer_keeps_add_note_words_it_happens_to_contain(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _answer_words(page, "First words")
        card = page.locator(CARD)
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        _say(page).first.fill("ship")
        card.locator('[data-note-action="edit"][data-key="decision"]').click()
        card.locator('[data-note-edit="question-11"][data-key="decision"]').fill("We ship on Friday")
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/decision", 1200, "ok"])
        card.locator('[data-note-action="save"][data-key="decision"]').click()
        page.wait_for_timeout(300)  # the edit is on its way; he types on in the Add note box
        _say(page).first.press_sequentially(" fast")
        page.wait_for_function(f"() => ({QUESTION})().decision.text === 'We ship on Friday' && !({QUESTION})().decision.pending")
        page.wait_for_timeout(400)
        assert _drafts(page).get("say:question-11") == "ship fast"


def test_a_save_finished_on_another_tab_clears_its_own_documents_draft(tmp_path):
    directory = _with_plan(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/decision", 1500, "ok"])
        _say(page).fill(SAY)
        _answer(page, "choice")
        page.evaluate("() => window.AA.go({view: 'plans', plan: 'alpha'})")
        playwright.expect(page.frame_locator("#content-frame").locator("h1")).to_have_text("Alpha")
        page.wait_for_timeout(2000)  # the save finishes while Plans is open
        page.evaluate("() => window.AA.go({view: 'review'})")
        page.frame_locator("#content-frame").locator('[data-anchor-id="s:checks"]').wait_for(state="attached")
        feedback(page)
        _send(page)
        _sent(page)
        card = _q11(directory)
        assert not card.get("decision_history") and json.dumps(card["replies"]).count(SAY) == 1, card["replies"]
        rounds = _rounds(directory)
        assert len(rounds) == 1 and json.dumps(rounds[0]["answers"]).count(SAY) == 1


# ── F4: confirmed cards and older reads ────────────────────────────────────
@pytest.mark.parametrize("action", ["delete", "archive"])
def test_a_deleted_or_archived_comment_never_comes_back_when_an_older_read_lands(tmp_path, action):
    directory = _directory(tmp_path)
    words = f"A note I then {action}"
    open_card = f"() => window.AnnotateDocs.comments().some(c => c.text === '{words}' && c.status !== 'archived')"
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        frame = page.frame_locator("#content-frame")
        # A poll's read, asked now and held until after the comment is made and deleted.
        page.evaluate("() => { window.__net.holdFull = false; }")
        page.evaluate("""() => { const n = window.__net, real = window.fetch; n.hold = true;
            window.fetch = async (u, o) => {
                if (n.hold && (!o || !o.method || o.method === 'GET') && /comments\\.json/.test(String(u))) {
                    n.hold = false; const r = await real(u, o), body = await r.text();
                    await new Promise(go => { n.release = go; });
                    return new Response(r.status === 304 ? null : body, { status: r.status, headers: r.headers });
                }
                return real(u, o);
            }; }""")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("() => !!window.__net.release")
        page.evaluate("() => { window.__net.failReads = true; }")
        frame.locator('[data-anchor-id="s:checks"] h2').click(position={"x": 10, "y": 5})
        page.locator("#pop-ta").fill(words)
        page.locator("#pop-save").click()
        page.wait_for_function(f"() => window.AnnotateDocs.comments().some(c => c.text === '{words}' && !c.pending)")
        page.on("dialog", lambda d: d.accept())
        card = page.locator("#comment-list .citem", has_text=words)
        card.locator('[data-action="menu"]').click()
        card.locator(f'[data-action="{action}"]').click()
        page.wait_for_function(f"() => !({open_card})()")
        page.evaluate("() => window.__net.release()")
        page.wait_for_timeout(600)
        page.evaluate("async () => { window.AnnotateDocs.park(); await window.AnnotateDocs.activate('review', null, true); }")
        assert not page.evaluate(open_card)
        stored = [c for items in _store(directory).get("archived", {}).values() for c in items if c.get("text") == words]
        assert len(stored) == (1 if action == "archive" else 0)


def test_two_notes_whose_answers_cross_both_stay_when_an_older_read_lands(tmp_path):
    # The first note's answer comes back after the second's: the map must keep the newer card.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _answer_words(page, "First words")
        card = page.locator(CARD)
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        page.evaluate("""() => { const n = window.__net, real = window.fetch; n.hold = true; let replies = 0;
            window.fetch = async (u, o) => {
                const method = (o && o.method) || 'GET';
                if (n.hold && method === 'GET' && /comments\\.json/.test(String(u))) {
                    n.hold = false; const r = await real(u, o), body = await r.text();
                    await new Promise(go => { n.release = go; });
                    return new Response(r.status === 304 ? null : body, { status: r.status, headers: r.headers });
                }
                if (method === 'POST' && /\\/reply/.test(String(u)) && ++replies === 1) {
                    const r = await real(u, o); await new Promise(go => setTimeout(go, 1500)); return r;
                }
                return real(u, o);
            }; }""")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("() => !!window.__net.release")
        page.evaluate("() => { window.__net.failReads = true; }")
        for words in ("Note one", "Note two"):
            _say(page).first.fill(words)
            card.locator('[data-note-action="add"]').click()
            page.wait_for_timeout(300)
        page.wait_for_timeout(2000)  # both answers are back, the first one last
        page.evaluate("() => window.__net.release()")
        page.wait_for_timeout(600)
        # Send's own read fails too, so it goes on with the store it holds: the older read, patched.
        _send(page)
        _sent(page, timeout=20000)
        texts = page.evaluate(f"() => (({QUESTION})().replies || []).map(r => r.text)")
        assert "Note one" in texts and "Note two" in texts, texts
        stored = [r["text"] for r in _q11(directory)["replies"]]
        assert stored.count("Note one") == 1 and stored.count("Note two") == 1, stored


def test_a_card_the_agent_moved_shows_once_at_its_new_anchor_right_after_the_save(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _agent(base, "api/comments/question-11", {"anchor_id": "s:checks"}, method="PUT")
        _say(page).fill(SAY)
        page.evaluate("() => { window.__net.failReads = true; }")
        _answer(page, "words")
        page.wait_for_function(SAVED)
        page.wait_for_timeout(300)
        where = page.evaluate("() => window.AnnotateDocs.comments().filter(c => c.id === 'question-11').map(c => c.anchor_id)")
        assert where == ["s:checks"], where


# ── F5: a note edit on its way when Send is pressed ────────────────────────
def test_send_waits_for_a_note_edit_on_its_way(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _answer_words(page, "First words")
        card = page.locator(CARD)
        if card.locator('[data-action="open-card"]').count():
            card.locator('[data-action="open-card"]').click()
        _say(page).first.fill("Note one")
        card.locator('[data-note-action="add"]').click()
        page.wait_for_function("() => (window.AnnotateDocs.comments().find(c => c.id === 'question-11').replies || []).some(r => r.text === 'Note one' && !r.pending)")
        page.wait_for_timeout(400)
        key = page.evaluate("""() => [...document.querySelectorAll('#comment-list [data-comment-id="question-11"] [data-note-action="edit"]')]
            .map(b => b.dataset.key).find(k => k !== 'decision')""")
        card.locator(f'[data-note-action="edit"][data-key="{key}"]').click()
        card.locator(f'[data-note-edit="question-11"][data-key="{key}"]').fill("Note two")
        page.evaluate(SLOW_POSTS, [r"/api/comments/question-11/replies/", 1500, "ok"])
        card.locator(f'[data-note-action="save"][data-key="{key}"]').click()
        page.wait_for_timeout(100)
        _send(page)
        _sent(page, timeout=20000)
        answers = [a for r in _rounds(directory) for a in r["answers"] if a["comment_id"] == "question-11"]
        assert len(answers) == 1 and "Note two" in answers[0]["text"] and "Note one" not in answers[0]["text"], answers


# ── F6: the words are those on screen when Send is pressed ─────────────────
def test_words_typed_after_pressing_send_stay_for_the_next_send(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate("() => { window.__net.readMs = 1500; }")
        _send(page)
        page.wait_for_timeout(300)  # Send is reading the store
        page.evaluate("""() => { const ta = document.querySelector('#comment-list [data-decision-say-ta="question-11"]');
            ta.value = ta.value + ' and more'; ta.dispatchEvent(new Event('input', { bubbles: true })); }""")
        _sent(page, timeout=20000)
        answers = [a for r in _rounds(directory) for a in r["answers"] if a["comment_id"] == "question-11"]
        assert [a["text"] for a in answers] == [SAY], answers
        assert _drafts(page).get("say:question-11") == "and more"


# ── F7: an old store on screen never leaves saved answers behind ───────────
def test_a_send_takes_every_answer_the_server_holds_even_when_the_page_is_behind(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        page.evaluate(NET)
        feedback(page)
        _reply(page).fill(REPLY)
        page.locator('[data-action="reply"][data-id="reply-card"]').click()
        page.wait_for_function("() => !document.querySelector('#comment-list .thread-reply.is-pending')")
        # He answered #11 on another device; this page's reads fail, so it never learns of it.
        page.evaluate("() => { window.__net.failReads = true; }")
        _as_reviewer(base, "api/comments/question-11/decision", {"verdict": "comment", "text": SAY, "defer_push": True})
        _send(page)
        _sent(page, timeout=20000)
        assert not _q11(directory)["decision"].get("round_pending")
        answers = [a for r in _rounds(directory) for a in r["answers"]]
        assert [a["text"] for a in answers if a["comment_id"] == "question-11"] == [SAY]
        assert len(_outbox(tmp_path)) == 1


# ── F8: "nothing new" claims only what it knows ────────────────────────────
def test_nothing_new_to_send_claims_no_earlier_send_without_one(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _answer_words(page)
        _agent(base, "api/comments/question-11", {"status": "archived"}, method="PUT")
        _send(page)
        _sent(page)
        playwright.expect(page.locator("#send-note")).to_have_text("Nothing new to send.")
        assert _rounds(directory) == []


# ── F9: the delivery check after a round has a time limit ──────────────────
def test_a_stalled_delivery_check_never_holds_send(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _say(page).fill(SAY)
        page.evaluate("""() => { const real = window.fetch;
            window.fetch = (u, o) => /api\\/delivery/.test(String(u)) ? new Promise(() => {}) : real(u, o); }""")
        _send(page)
        _sent(page, timeout=12000)
        assert len(_rounds(directory)) == 1


# ── F11: a Findings choice carries the words typed with it ─────────────────
def test_a_findings_choice_sends_the_comment_typed_with_it(tmp_path, findings):  # noqa: F811
    with browser_page(tmp_path, findings) as (page, _):
        go(page, "findings")
        open_finding(page, "finding-22")
        page.locator("#f-compose").fill("Only on keyboard focus")
        page.locator("#f-change").click()
        page.locator('[data-opt="fix"]').click()
        page.wait_for_timeout(1000)
        card = json.loads((findings / "comments.json").read_text())["anchors"]["finding:focus"][0]
        assert card["decision"]["text"] == "Fix it\n\nOnly on keyboard focus", card["decision"]
        assert page.locator("#f-compose").input_value() == ""
