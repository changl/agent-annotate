"""Your own comments and worded answers can be edited and sent again, and each
says whether it has been sent (Chang, 2026-10-30)."""

import json
import time
from contextlib import contextmanager

import pytest
from test_keep_drafts import _directory, _loaded, _session

playwright = pytest.importorskip("playwright.sync_api")


def _stored(directory, cid):
    return next(c for items in json.loads((directory / "comments.json").read_text())["anchors"].values()
                for c in items if c["id"] == cid)


def _send(page):
    page.locator("#send-btn").click()
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")


def _card(page, text):
    return page.locator("#comment-list .citem", has_text=text).first


def _answered_in_words(page, text):
    """A saved word answer on question-11, as a page load shows it. Round 23: typing alone answers at
    Send, so the card has no button that saves words before it; the route is the one that button used."""
    page.evaluate("""async t => {
        const r = await fetch('./api/comments/question-11/decision', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({verdict: 'comment', text: t, defer_push: true})});
        if (!r.ok) throw new Error(await r.text());
    }""", text)
    page.reload(wait_until="networkidle")
    _loaded(page)


def test_edit_your_comment_and_send_it_again(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        page.frame_locator("#content-frame").locator('[data-anchor-id="s:checks"] h2').click(position={"x": 10, "y": 5})
        page.locator("#pop-ta").fill("Build note, first take")
        page.locator("#pop-save").click()
        card = _card(page, "Build note, first take")
        card.wait_for()
        assert card.locator(".citem-num.is-pending").count() == 1 and card.locator(".send-state").count() == 0
        _send(page)
        playwright.expect(_card(page, "Build note, first take").locator(".send-state")).to_have_text("Waiting for the agent")
        card = _card(page, "Build note, first take")

        card.locator('[data-action="edit"]').click()
        box = page.locator("#comment-list .edit-ta")
        assert box.input_value() == "Build note, first take"
        box.fill("Build note, corrected")
        page.locator('#comment-list [data-action="edit-save"]').click()
        card = _card(page, "Build note, corrected")
        card.wait_for()
        assert "(edited)" in card.inner_text()
        assert card.locator(".citem-num.is-pending").count() == 1 and card.locator(".send-state").count() == 0
        cid = card.get_attribute("data-comment-id")
        assert _stored(directory, cid)["text"] == "Build note, corrected"
        _send(page)
        page.wait_for_function("id => document.querySelector(`#comment-list [data-comment-id='${id}'] .send-state`)?.textContent === 'Waiting for the agent'", arg=cid)


def _round_answers(directory):
    # What each Send delivered (a round or a push), as the page's history keeps it.
    path = directory / "rounds.ndjson"
    rounds = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    return rounds[-1]["answers"] if rounds else []


@contextmanager
def _evidence_on_timeout(page, item, what):
    """agent-annotate-pla: on M1Max16 under load this wait timed out once and we
    could not reproduce it; a timeout here carries the card, the requests still
    open and any error the card shows, so the next one explains itself."""
    open_requests = {}
    started = time.monotonic()
    on_request = lambda r: open_requests.__setitem__(id(r), f"{r.method} {r.url.split('/', 3)[-1][:80]} +{time.monotonic() - started:.2f}s")  # noqa: E731
    on_done = lambda r: open_requests.pop(id(r), None)  # noqa: E731
    page.on("request", on_request)
    page.on("requestfinished", on_done)
    page.on("requestfailed", on_done)
    try:
        yield
    except playwright.Error as exc:
        if "Timeout" not in str(exc):
            raise
        card = item.evaluate("el => el.outerHTML")[:4000] if item.count() else "(card not in the document)"
        feedback = page.evaluate("""() => [...document.querySelectorAll('.decision-feedback'),
            ...document.querySelector('#content-frame').contentDocument.querySelectorAll('.annotate-decision-feedback, .decision-feedback')]
            .map(e => e.textContent.trim()).filter(Boolean)""")
        raise AssertionError(f"{what} after {time.monotonic() - started:.1f}s\nopen requests: {list(open_requests.values())}\n"
                             f"feedback: {feedback}\ncard: {card}") from exc
    finally:
        page.remove_listener("request", on_request)
        page.remove_listener("requestfinished", on_done)
        page.remove_listener("requestfailed", on_done)


def test_an_older_store_read_landing_late_keeps_the_saved_edit(tmp_path):
    """agent-annotate-pla: the 8 s poll and the read after Save overlapped; the
    older answer landed last and put the note back as it was before the save."""
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        frame = page.frame_locator("#content-frame")
        item = frame.locator('[data-strip-item="question-11"]')
        decision = "() => window.AnnotateDocs.comments().find(c => c.id === 'question-11').decision || {}"
        saved = f"t => {{ const d = ({decision})(); return !d.pending && (d.text || '').includes(t); }}"
        _answered_in_words(page, "Change the time to 10:30")
        page.wait_for_function(saved, arg="Change the time to 10:30")
        # A store read starts now, before the edit; its answer is held back.
        page.evaluate("""() => {
            const real = window.fetch;
            window.fetch = async (u, o) => {
                if (!(window.__hold && String(u).includes('comments.json'))) return real(u, o);
                // A full answer, as when the store changed since the last read.
                const r = await real(u, { ...o, headers: {} });
                const body = await r.text();
                await new Promise(go => { window.__release = go; });
                return new Response(body, { status: r.status, headers: r.headers });
            };
            window.__hold = true;
            window.__late = window.AnnotateDocs.refreshStore();
            window.__hold = false;
        }""")
        page.wait_for_function("() => window.__release")
        frame.locator(".annotate-sfold-bar button").click()
        item.locator(".annotate-folded-row").click()
        item.locator(".annotate-answer-note").first.locator(".annotate-note-edit-btn").click()
        item.locator("textarea.annotate-note-edit").fill("Change the time to 10:30 and leave the roll-out time blank")
        item.locator(".annotate-note-save").click()
        page.wait_for_function(saved, arg="roll-out time blank")
        page.evaluate("async () => { window.__release(); await window.__late; }")  # the older answer lands last
        assert "roll-out time blank" in page.evaluate(f"() => ({decision})().text")


def test_notes_add_up_and_every_one_reaches_the_agent(tmp_path):
    """#2659: a second worded answer replaced the first, and only the second was sent."""
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        page.on("dialog", lambda d: d.accept())
        frame = page.frame_locator("#content-frame")
        item = frame.locator('[data-strip-item="question-11"]')
        _answered_in_words(page, "Change the time to 10:30")
        frame.locator(".annotate-sfold-bar button").click()  # its section folds with it; a tap opens it
        item.locator(".annotate-folded-row").click()  # then the card
        item.locator(".annotate-add-note textarea").wait_for()
        for text in ("Send the reminder at 8:30AM", "Typo, ignore this"):
            item.locator(".annotate-add-note textarea").fill(text)
            item.locator(".annotate-note-add").click()
            page.wait_for_function("t => document.querySelector('#content-frame').contentDocument.body.textContent.includes(t)", arg=text)
        notes = item.locator(".annotate-answer-note-txt")
        assert notes.all_inner_texts() == ["Change the time to 10:30", "Send the reminder at 8:30AM", "Typo, ignore this"]
        # Delete the unsent typo; edit the first note.
        item.locator(".annotate-answer-note", has_text="Typo").locator(".annotate-note-delete-btn").click()
        page.wait_for_function("() => !document.querySelector('#content-frame').contentDocument.body.textContent.includes('Typo, ignore')")
        item.locator(".annotate-answer-note").first.locator(".annotate-note-edit-btn").click()
        edit = item.locator("textarea.annotate-note-edit")
        assert edit.input_value() == "Change the time to 10:30"
        edit.fill("Change the time to 10:30 and leave the roll-out time blank")
        with _evidence_on_timeout(page, item, "the edited note never showed"):
            item.locator(".annotate-note-save").click()
            page.wait_for_function("() => document.querySelector('#content-frame').contentDocument.body.textContent.includes('roll-out time blank')")
        assert item.locator(".annotate-send-state.is-pending").count() == 2
        _send(page)
        page.wait_for_function("() => document.querySelector('#content-frame').contentDocument.querySelectorAll('.annotate-send-state.is-pending').length === 0")
        answer = next(a for a in _round_answers(directory) if a["comment_id"] == "question-11")
        assert "roll-out time blank" in answer["text"] and "Send the reminder at 8:30AM" in answer["text"]
        assert "Typo" not in answer["text"]
        # A note added after Send goes with the next one, alone.
        item.locator(".annotate-folded-row").click()
        item.locator(".annotate-add-note textarea").fill("One more thing: tell QA")
        item.locator(".annotate-note-add").click()
        page.wait_for_function("() => document.querySelector('#content-frame').contentDocument.querySelectorAll('.annotate-send-state.is-pending').length === 1")
        _send(page)
        for _ in range(50):
            later = [a for a in _round_answers(directory) if a["comment_id"] == "question-11"]
            if later and later[0]["text"] == "One more thing: tell QA":
                break
            page.wait_for_timeout(100)
        assert later[0]["text"] == "One more thing: tell QA"


def test_changing_the_choice_keeps_the_notes(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        item = page.frame_locator("#content-frame").locator('[data-strip-item="question-11"]')
        item.locator("textarea").fill("After the demo")
        item.locator(".annotate-decision-btns button").first.click()  # Ship now, with a note
        page.frame_locator("#content-frame").locator(".annotate-sfold-bar button").click()
        item.locator(".annotate-folded-row").click()
        item.locator(".annotate-answer-change").click()
        assert "Your notes stay" in item.inner_text()
        # Changing keeps every way to answer, words included (2026-10-31): the words box (round 23).
        assert item.locator("textarea.annotate-decision-cmt").count() == 1
        item.locator("textarea.annotate-decision-cmt").fill("Tell QA first")
        item.locator(".annotate-decision-btns button", has_text="Ship later").click()
        page.wait_for_function("() => document.querySelector('#content-frame').contentDocument.querySelector('.annotate-folded-what')?.textContent === 'Ship later'")
        assert _stored(directory, "question-11")["decision"]["text"] == "Ship later\n\nAfter the demo\n\nTell QA first"


def test_the_send_summary_uses_the_screen(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        page.locator('#comment-list [data-decision-say-ta="question-11"]').fill("Ship now")
        page.locator("#send-btn").click()
        box = page.locator("#round-confirm").bounding_box()
        # The reading list's full 780 px measure (Chang approved send-final, 2026-10-31), not a cramped box.
        assert box["width"] >= 780
        assert box["y"] >= 0 and box["y"] + box["height"] <= page.viewport_size["height"]


def test_delete_an_unsent_comment_but_not_a_sent_one(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        page.on("dialog", lambda d: d.accept())
        frame = page.frame_locator("#content-frame")
        for text, where in (("Typed by accident", '[data-anchor-id="s:checks"] h2'), ("Meant this one", '[data-anchor-id="s:checks:p1"]')):
            frame.locator(where).first.click(position={"x": 10, "y": 5})
            page.locator("#pop-ta").fill(text)
            page.locator("#pop-save").click()
            _card(page, text).wait_for()
        card = _card(page, "Typed by accident")
        card.locator('[data-action="delete"]').click()
        page.wait_for_function("() => !document.querySelector('#comment-list').textContent.includes('Typed by accident')")
        texts = [c["text"] for items in json.loads((directory / "comments.json").read_text())["anchors"].values() for c in items]
        assert "Typed by accident" not in texts and "Meant this one" in texts
        _send(page)
        card = _card(page, "Meant this one")
        playwright.expect(card.locator(".send-state")).to_have_text("Waiting for the agent")
        assert card.locator('[data-action="delete"]').count() == 0
        assert card.locator('[data-action="edit"]').count() == 1
