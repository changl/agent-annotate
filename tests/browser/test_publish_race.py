"""A publication that lands mid-Send or mid-Refresh never splits the page across two versions (agent-annotate-d41)."""

import json

import pytest
from single_page import CHROME, feedback
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_after_update import publish_next

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")


def rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def pending_answer(directory):
    store = json.loads((directory / "comments.json").read_text())
    card = store["anchors"]["d:q11"][0]
    return (card.get("decision") or {}).get("round_pending")


def test_a_publish_between_the_send_check_and_its_answer_does_not_send(tmp_path, monkeypatch):
    # Repro 1: the Send's first store read is answered for v1, then v2 is published
    # before that answer reaches the browser. The Send must not go out on v1.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
        page.wait_for_function("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11')"
                               "?.decision?.round_pending && !document.querySelector('[data-comment-id=question-11] .is-pending-save')")
        page.locator("#send-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="visible")
        held = []

        def preflight(route):
            if held:
                return route.continue_()
            held.append(route.request.url)
            response = route.fetch()  # the server answers for v1 ...
            publish_next(tmp_path, directory, base, True)  # ... then v2 is published
            route.fulfill(response=response)

        page.route("**/comments.json?view=*", preflight)
        page.locator("#round-submit-btn").click()
        # The summary stays open and says why; on 2.40.4 it closed with "Sent" and the round went out on v1.
        playwright.expect(page.locator("#round-confirm-sub")).to_contain_text("newer version")
        playwright.expect(page.locator("#round-confirm-backdrop")).to_be_visible()
        assert held and rounds(directory) == [] and sends == []
        assert pending_answer(directory), "the reviewer's answer is no longer pending"
        playwright.expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")
        # The reviewer closes the summary, taps Refresh and sends again: the same answer goes out once, on v2.
        page.locator("#round-cancel-btn").click()
        page.locator("#aa-fresh").click()
        page.wait_for_function("() => document.querySelector('#content-frame').dataset.version === 'v2'")
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        sent = rounds(directory)
        assert [r["version"] for r in sent] == ["v2"]
        assert "question-11" in [a["comment_id"] for a in sent[0]["answers"]]
        assert not pending_answer(directory)


def test_refresh_with_a_metadata_read_held_open_shows_one_version(tmp_path, monkeypatch):
    # Repro 2: a poll's current.meta.json read is held while v2 is published and its store read
    # arrives. Refresh must show v2 whole, not v2's cards beside the v1 document.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, _sends):
        base = page.url.split("#")[0]
        held = []
        page.route("**/current.meta.json*", lambda route: held.append(route))
        publish_next(tmp_path, directory, base, True)
        with page.expect_response(lambda r: "comments.json?view=" in r.url):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        # The poll's store read brought v2; its metadata read is still held.
        assert held, "the poll made no metadata read to hold"
        page.locator("#aa-fresh").click()
        try:
            page.wait_for_function("() => document.querySelector('#content-frame').dataset.version === 'v2'", timeout=3000)
        except playwright.TimeoutError:
            pass  # reported below with what is on screen
        shown = page.evaluate("""() => ({frame: document.querySelector('#content-frame').dataset.version,
            banner: document.querySelector('#aa-fresh .aa-fresh-v').textContent,
            cards: [...document.querySelectorAll('#comment-list [data-comment-id]')].map(el => el.dataset.commentId)
              .map(id => window.AnnotateDocs.comments().find(c => c.id === id)?.version)})""")
        for route in held:
            route.continue_()
        page.unroute("**/current.meta.json*")
        # On 2.40.4: {'frame': 'v1', 'banner': 'v2', 'cards': ['v2']}, v2's question in the v1 document.
        assert shown["frame"] == "v2" and shown["cards"] and set(shown["cards"]) == {"v2"}, shown
