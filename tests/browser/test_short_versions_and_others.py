"""2.43.12: the short list of versions (#40128) together with the press on Refresh (agent-annotate-gtuk) and the reply rule (agent-annotate-mmz9)."""

import json

import pytest
from review_fixtures import complete
from test_keep_drafts import _agent, _directory, _poll, _publish_v2, _session
from test_other_plan import _hold, _wait_for
from test_poll_requests import _manual
from test_short_versions import SHORT, _close, _many, _open, _rows

from agent_annotate.pagegen import generate

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect


def _publish_v3(tmp_path, directory):
    source = tmp_path / "review.md"
    source.write_text(source.read_text().replace("version: v2", "version: v3"))
    generate(source, directory)
    complete(directory)


def test_a_press_knows_a_version_by_its_name_alone(tmp_path):
    """The check has read the versions, up to v3, and still waits for the cards. The button names v2, of which the short list
    has the name only: the page knows it, so the press opens v3 at once."""
    directory = _directory(tmp_path)
    _many(directory)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        _publish_v2(tmp_path, directory)
        _poll(page, 2)
        button = page.locator("#aa-fresh .aa-fresh-v")
        expect(button).to_have_text("v2")
        kept, let_go = _hold(page, "**/comments.json*")
        _publish_v3(tmp_path, directory)
        with page.expect_response(SHORT) as read:
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # a check starts
        meta = read.value.json()
        assert meta["history_short"] and {"version": "v2"} in meta["history"] and meta["current"] == "v3"
        _wait_for(page, kept)
        page.wait_for_timeout(300)  # the page takes the answer
        expect(button).to_have_text("v2")
        page.locator("#aa-fresh").click()
        page.wait_for_function("() => document.getElementById('content-frame').dataset.version === 'v3'", timeout=8000)
        let_go()


def test_history_counts_a_card_that_needs_the_reviewer_on_the_version_on_screen(tmp_path):
    """A card of an older version with the agent's reply last: under Needs you with the short list, and once History has the
    whole one it counts on the version on screen, not on its own."""
    directory = _directory(tmp_path)
    _many(directory)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["s:mine"] = [{
        "id": "mine", "anchor_id": "s:mine", "version": "old30", "author": "reviewer@example.com", "status": "open", "text": "Which tile?",
        "replies": [], "created_at": "2026-09-01T12:00:00Z", "flagged_for_session": True, "flagged_at": "2026-09-01T13:00:00Z"}]
    path.write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        needs = page.locator('#comment-list [data-section="needs"] [data-comment-id="mine"]')
        here, old = (page.locator(f'#vrail-body-review .vrow[data-version="{v}"]') for v in ("v1", "old30"))

        def count():
            _open(page)
            expect(_rows(page)).to_have_count(20)
            expect(old).to_contain_text("Label 30")  # the whole list is there
            expect(old.locator(".vrow-badge")).to_have_count(0)
            badge = here.locator(".vrow-badge")
            return int(badge.text_content()) if badge.count() else 0

        before = count()
        _close(page)
        expect(needs).to_have_count(0)
        _agent(base, "api/comments/mine/reply", {"text": "The blue one?"})
        _poll(page, 2)
        page.locator("#aa-fresh").click()
        expect(needs).to_have_count(1)
        assert count() == before + 1
