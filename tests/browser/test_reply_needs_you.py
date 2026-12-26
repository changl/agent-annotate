"""agent-annotate-mmz9: feedback on an older version that the agent answered with a question of its own waits for the reviewer."""
import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_earlier_pages import EARLIER, WIDTHS
from test_keep_drafts import _agent
from test_other_plan import _go, plans  # noqa: F401  a fixture

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
expect = playwright.expect


@WIDTHS
@pytest.mark.parametrize("held", [False, True], ids=["earlier-closed", "earlier-open"])
@pytest.mark.parametrize("place", ["review", "plan"])
def test_an_older_card_with_the_agents_reply_needs_the_reviewer_until_it_is_resolved(plans, width, place, held):  # noqa: F811
    page, directory = plans
    path = directory / "comments.json"

    def change(**fields):
        store = json.loads(path.read_text())
        card = (store["anchors"].get("s:mine") or [{}])[0]
        store["anchors"]["s:mine"] = [{**card, **fields}]
        path.write_text(json.dumps(store))

    change(id="mine", anchor_id="s:mine", version="v0" if place == "review" else "v1", author="reviewer@example.com", status="open", text="Which tile?", replies=[],
           created_at="2026-09-01T12:00:00Z", flagged_for_session=True, flagged_at="2026-09-01T13:00:00Z", **({} if place == "review" else {"doc": "plan:alpha", "category": "plans"}))
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    if place == "plan":
        _go(page, "plans", "alpha")
    needs, earlier = (page.locator(f'#comment-list [data-section="{s}"] [data-comment-id="mine"]') for s in ("needs", "earlier"))
    news, badge = page.locator("#aa-fresh .aa-fresh-n"), page.locator("#tab-feedback-n")
    before = int(badge.text_content())
    if held:  # a page of 50 with the card on it
        page.locator(EARLIER).click()
        expect(earlier).to_have_count(1)
    expect(needs).to_have_count(0)

    _agent(page.url.split("#")[0], "api/comments/mine/reply", {"text": "The blue one?"})
    rows._polls(page, 1)
    if held:
        expect(news).to_be_hidden()  # a reply on a card this tab shows is no new item (#136)
    else:
        expect(news).to_have_text("1")
    expect(needs).to_have_count(0)  # nothing moves by itself
    for _ in range(3):  # the Refresh, and then the old page read again without it
        page.evaluate("() => AnnotateDocs.reload()")
        page.wait_for_timeout(600)
        rows._polls(page, 1)
        assert page.evaluate("() => !!AnnotateDocs.findComment('mine')")
        expect(needs).to_have_count(1)
        expect(earlier).to_have_count(0)
        expect(badge).to_have_text(str(before + 1))
    expect(page.locator('#comment-list [data-reply-for="mine"]')).to_have_count(1)

    # An old store can hold null behind the last reply: it is nobody's word (review 36).
    change(replies=[*json.loads(path.read_text())["anchors"]["s:mine"][0]["replies"], None])
    rows._polls(page, 1)
    page.evaluate("() => AnnotateDocs.reload()")
    page.wait_for_timeout(600)
    expect(needs).to_have_count(1)
    expect(badge).to_have_text(str(before + 1))

    change(status="resolved_in_version", resolved_in_version="v2")  # the agent's reply is still the last one
    rows._polls(page, 1)
    page.evaluate("() => AnnotateDocs.reload()")
    page.wait_for_timeout(600)
    expect(needs).to_have_count(0)
    expect(badge).to_have_text(str(before))
    if not held:
        page.locator(EARLIER).click()
    expect(earlier).to_have_count(1)
