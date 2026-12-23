"""em5q repair 2, part G: an answer whose save was not confirmed goes only as the summary lists it.

Each case runs with the save never stored ("never": the request fails) and with it stored but its
answer lost ("lost"). Counts are exact: recorded rounds, durable outbox entries, and the answer
field as stored and as the round carries it.
"""

import json

import pytest
from single_page import feedback
from test_keep_drafts import REPLY_URL, SLOW_POSTS, _directory, _drafts, _reply, _say
from test_saved_answer_stays import CARD, _answer, _session
from test_send_first_time import _outbox, _q11, _rounds, _sent

playwright = pytest.importorskip("playwright.sync_api")
REAL = "() => { window.fetch = window.__realFetch || window.fetch; }"
DECISION = r"/api/comments/question-11/decision"
QUESTION = "() => window.AnnotateDocs.comments().find(c => c.id === 'question-11')"
MODES = {"never": "fail", "lost": "lose"}


def _fails(page, pattern, mode):
    page.evaluate(SLOW_POSTS, [pattern, 100, MODES[mode]])


def _q11_answers(directory):
    return [a["text"] for r in _rounds(directory) for a in r.get("answers", []) if a.get("comment_id") == "question-11"]


def _summary(page):
    page.locator("#send-btn").click()
    box = page.locator("#round-confirm-backdrop")
    box.wait_for(state="visible")
    return box.inner_text()


def _submit(page):
    page.locator("#round-submit-btn").click()
    _sent(page, timeout=40000)
    page.wait_for_timeout(500)


def _choice_fails(page, mode, words=None):
    if words:
        _say(page).fill(words)
    _fails(page, DECISION, mode)
    _answer(page, "choice")
    page.locator(CARD).locator(".decision-feedback.is-error").wait_for()
    page.evaluate(REAL)


# ── G1/G2: a failed choice is listed, counted and sent once ────────────────
@pytest.mark.parametrize("mode", ["never", "lost"])
def test_a_choice_whose_save_failed_is_listed_and_sent_once(tmp_path, mode):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _choice_fails(page, mode)
        note = page.locator(CARD).locator(".decision-feedback.is-error").inner_text()
        assert "Not confirmed as saved" in note and "Ship now" in note and "next Send" in note, note
        _reply(page).fill("A reply on another card")
        page.wait_for_timeout(300)
        assert page.locator("#send-btn").is_enabled()
        summary = _summary(page)
        assert "Ship now" in summary and "A reply on another card" in summary, summary
        _submit(page)
        card = _q11(directory)
        assert card["decision"]["text"] == "Ship now" and not card["decision"].get("round_pending")
        assert not card.get("decision_history")
        assert _q11_answers(directory) == ["Ship now"]
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1


# ── G3: words changed after the failed choice replace the old words ────────
@pytest.mark.parametrize("mode", ["never", "lost"])
def test_words_changed_after_a_failed_choice_go_with_it_and_the_old_words_never(tmp_path, mode):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _choice_fails(page, mode, "old words he removed")
        _say(page).first.fill("new words")
        page.wait_for_timeout(300)
        summary = _summary(page)
        assert "Ship now" in summary and "new words" in summary and "old words" not in summary, summary
        _submit(page)
        card = _q11(directory)
        assert card["decision"]["text"] == "Ship now\n\nnew words", card["decision"]
        assert _q11_answers(directory) == ["Ship now\n\nnew words"]
        assert not any(r["text"] == "new words" for r in card.get("replies", []))  # not a separate reply
        assert "old words" not in json.dumps(_rounds(directory))
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1
        assert len(card.get("decision_history") or []) == (1 if mode == "lost" else 0)  # lost: revised
        assert not _drafts(page).get("say:question-11")


@pytest.mark.parametrize("mode", ["never", "lost"])
def test_a_failed_choice_with_its_words_emptied_goes_as_the_choice_alone(tmp_path, mode):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _choice_fails(page, mode, "words he then removed")
        _say(page).first.fill("")
        page.wait_for_timeout(300)
        assert "words he then removed" not in _summary(page)
        _submit(page)
        assert _q11(directory)["decision"]["text"] == "Ship now"
        assert _q11_answers(directory) == ["Ship now"]
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1


# ── G4: a words-only answer and a reply follow the same rule ───────────────
def _words_fail(page, mode, words="First words"):
    _say(page).fill(words)
    _fails(page, DECISION, mode)
    _answer(page, "words")
    page.locator(CARD).locator(".decision-feedback.is-error").wait_for()
    page.evaluate(REAL)


@pytest.mark.parametrize("mode", ["never", "lost"])
@pytest.mark.parametrize("change", ["unchanged", "changed"])
def test_a_words_only_answer_whose_save_failed_goes_as_its_box_reads(tmp_path, mode, change):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _words_fail(page, mode)
        words = "First words"
        if change == "changed":
            words = "Second words"
            _say(page).first.fill(words)
            page.wait_for_timeout(300)
        summary = _summary(page)
        assert words in summary and (change == "unchanged" or "First words" not in summary), summary
        _submit(page)
        assert _q11(directory)["decision"]["text"] == words
        assert _q11_answers(directory) == [words]
        assert "First words" not in json.dumps(_rounds(directory)) or change == "unchanged"
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1


@pytest.mark.parametrize("mode", ["never", "lost"])
def test_a_words_only_answer_emptied_after_its_save_failed_is_not_sent_unseen(tmp_path, mode):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _reply(page).fill("A reply on another card")
        _words_fail(page, mode)
        _say(page).first.fill("")
        page.wait_for_timeout(300)
        assert "First words" not in _summary(page)
        page.locator("#round-submit-btn").click()
        if mode == "never":  # nothing was stored: the reply goes, the emptied answer does not
            _sent(page, timeout=40000)
            assert not _q11(directory).get("decision") and _q11_answers(directory) == []
            assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1
            return
        # Stored after all, and the summary did not list it: this Send sends nothing and says so;
        # the card now shows the stored answer, and the next Send lists it and sends it once.
        playwright.expect(page.locator("#round-confirm-sub")).to_contain_text("Nothing was sent")
        assert _rounds(directory) == [] and _outbox(tmp_path) == []
        page.locator("#round-cancel-btn").click()
        page.wait_for_function(f"() => (({QUESTION})().decision || {{}}).text === 'First words'")
        assert "First words" in _summary(page)
        _submit(page)
        assert _q11_answers(directory) == ["First words"]
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1


def _reply_fails(page, mode, words="Reply one"):
    # A lost answer is otherwise confirmed by the reply's own read-back: the reads fail meanwhile.
    page.route("**/comments.json*", lambda route: route.abort())
    _reply(page).fill(words)
    _fails(page, REPLY_URL, mode)
    page.locator('[data-action="reply"][data-id="reply-card"]').click()
    page.wait_for_function("() => document.querySelector('#comment-list [data-reply-for=\"reply-card\"]').value.includes('Reply one')")
    page.evaluate(REAL)
    page.unroute("**/comments.json*")


def _replies(directory, words):
    store = json.loads((directory / "comments.json").read_text())
    card = next(c for items in store["anchors"].values() for c in items if c["id"] == "reply-card")
    return [r["text"] for r in card.get("replies", []) if r["text"] in words]


@pytest.mark.parametrize("mode", ["never", "lost"])
@pytest.mark.parametrize("change", ["unchanged", "changed"])
def test_a_reply_whose_save_failed_goes_as_its_box_reads(tmp_path, mode, change):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _reply_fails(page, mode)
        if change == "changed":
            _reply(page).fill("Reply two")
            page.wait_for_timeout(300)
        summary = _summary(page)
        page.locator("#round-submit-btn").click()
        if mode == "lost" and change == "changed":
            # "Reply one" was stored, and the summary listed only "Reply two": nothing goes, and the
            # next summary lists both as they are.
            playwright.expect(page.locator("#round-confirm-sub")).to_contain_text("Nothing was sent")
            assert _rounds(directory) == [] and _outbox(tmp_path) == []
            return
        _sent(page, timeout=40000)
        words = "Reply one" if change == "unchanged" else "Reply two"
        assert words in summary
        assert _replies(directory, ("Reply one", "Reply two")) == [words]
        assert json.dumps([r.get("answers") for r in _rounds(directory)]).count(words) == 1
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1


# ── G6: a new comment whose save was not confirmed is never delivered unlisted ──
@pytest.mark.parametrize("mode", ["never", "lost"])
def test_a_new_comment_whose_save_was_not_confirmed_never_goes_unlisted(tmp_path, mode):
    directory = _directory(tmp_path)
    words = "A new comment whose save failed"
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        page.route("**/comments.json*", lambda route: route.abort())  # its own read-back cannot confirm it
        _fails(page, r"/api/comments(\?|$)", mode)
        page.frame_locator("#content-frame").locator('[data-anchor-id="s:checks"] h2').click(position={"x": 10, "y": 5})
        page.locator("#pop-ta").fill(words)
        page.locator("#pop-save").click()
        page.wait_for_function("() => !document.querySelector('#comment-list .citem.is-pending')", timeout=20000)
        page.wait_for_timeout(500)
        page.evaluate(REAL)
        page.unroute("**/comments.json*")
        _reply(page).fill("A reply on another card")
        page.wait_for_timeout(300)
        assert words not in _summary(page)
        page.locator("#round-submit-btn").click()
        stored = lambda: [c for items in json.loads((directory / "comments.json").read_text())["anchors"].values()  # noqa: E731
                          for c in items if c.get("text") == words]
        if mode == "never":  # nothing stored: the reply goes, the comment stays in its composer
            _sent(page, timeout=40000)
            assert stored() == [] and words not in json.dumps(_rounds(directory))
            assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1
            return
        # Stored after all, and not listed: nothing goes; the next summary lists it and sends it once.
        playwright.expect(page.locator("#round-confirm-sub")).to_contain_text("Nothing was sent")
        assert _rounds(directory) == [] and _outbox(tmp_path) == [] and len(stored()) == 1
        page.locator("#round-cancel-btn").click()
        page.wait_for_timeout(500)
        assert words in _summary(page)
        _submit(page)
        assert json.dumps([r.get("answers") for r in _rounds(directory)]).count(words) == 1
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1 and len(stored()) == 1


# ── G5: a read shows the unconfirmed save landed ───────────────────────────
@pytest.mark.parametrize("words", [None, "Words with it"])
def test_a_read_showing_the_save_landed_makes_it_an_ordinary_saved_answer(tmp_path, words):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base):
        feedback(page)
        _choice_fails(page, "lost", words)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expected = "Ship now" + ("\n\n" + words if words else "")
        page.wait_for_function(f"t => {{ const d = ({QUESTION})().decision || {{}}; return d.text === t && !d.pending; }}", arg=expected)
        page.wait_for_timeout(500)
        assert not page.locator(CARD).locator(".decision-feedback.is-error").count()
        assert not _drafts(page).get("say:question-11")
        summary = _summary(page)
        assert summary.count("Ship now") == 1, summary
        _submit(page)
        assert _q11_answers(directory) == [expected]
        assert not _q11(directory).get("decision_history")
        assert len(_rounds(directory)) == 1 and len(_outbox(tmp_path)) == 1
