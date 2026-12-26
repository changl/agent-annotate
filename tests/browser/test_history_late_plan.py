"""#40128 and agent-annotate-0bqr: a plan that could not be read when the page opened comes with a later check, while History is open."""
import json
from datetime import datetime, timezone

import pytest
import test_send_window_rows as rows
from single_page import CHROME, ready
from test_draft_document_keys import _type_gf
from test_history_one_answer import NOW, _look
from test_keep_drafts import _poll
from test_other_plan import WIDTHS, WORDS, _go, plans  # noqa: F401
from test_send_small_fix import _rounds

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
expect = playwright.expect
PLAN, LIST = "**/api/plans/alpha*", "**/api/categories*"
GENERAL = WORDS + ", all of it"
VERSION = "() => AnnotateDocs.version('plans')"


def _broken(route):
    route.fulfill(status=503, body="")


def _reload_without(page, pattern):
    _go(page, "review")
    page.route(pattern, _broken)
    page.reload(wait_until="networkidle")
    ready(page)
    assert not page.evaluate(VERSION)


def _comes(page, pattern):
    """It comes after everything else of its check, so nothing else of that check knows it."""
    def last(route):
        page.wait_for_timeout(500)
        route.continue_()
    page.unroute(pattern)
    page.route(pattern, last)
    for _ in range(25):  # it is asked for less and less often
        _poll(page)
        page.wait_for_timeout(900)
        if page.evaluate(VERSION):
            return
    raise AssertionError("the plan did not come")


def _sent_elsewhere(directory, label):
    with (directory / "rounds.ndjson").open("a") as out:
        out.write(json.dumps({"id": "elsewhere", "send_id": "elsewhere", "ts": datetime.now(timezone.utc).isoformat(), "version": "v2", "edits": [], "answers": [],
                              "receipt": [{"cat": "plans", "doc": "plan:alpha", "label": label, "answer": "Yes"}]}) + "\n")


@WIDTHS
def test_a_plan_that_comes_late_is_nothing_he_did(plans, width):  # noqa: F811
    """He opened a plan that could not be read, and History beside it. The plan comes by itself: what another computer sent goes on waiting for him."""
    page, directory = plans
    _go(page, "plans", "alpha")
    _type_gf(page, WORDS)
    _reload_without(page, PLAN)
    page.evaluate("() => { AA.go({ view: 'plans', plan: 'alpha' }); }")
    page.wait_for_function("() => document.getElementById('content-frame').dataset.doc === 'plans'")
    page.evaluate("() => { document.getElementById('tab-history').click(); if (innerWidth < 1000) AnnotateDocs.setMobileSheetOpen(true); }")  # and nothing else: the visit goes on until the plan is there
    body, line = page.locator("#vrail-body-plans"), "Sent from the other computer"
    expect(body.locator(".vrow")).to_have_count(2)  # the server knows them
    rows._polls(page, 1)
    _sent_elsewhere(directory, line)
    rows._polls(page, 1)
    expect(body).not_to_contain_text(line)
    _comes(page, PLAN)
    expect(body.locator('.vrow[aria-current="page"]')).to_have_attribute("data-version", "v2")
    expect(page.locator("#vrail-body-plans.is-blank")).to_have_count(0, timeout=2000)  # its states are known at once, not with the next check
    rows._polls(page, 1)
    expect(body).not_to_contain_text(line)
    page.locator("#aa-fresh").evaluate("b => b.click()")
    expect(body).to_contain_text(line)


@WIDTHS
@pytest.mark.parametrize("plan", ["came late", "came late with the list of plans", "has not come yet"])
def test_his_words_on_a_late_plan_are_in_history_at_once(plans, width, plan):  # noqa: F811
    """He sends while "All tabs" is open and History cannot be read: what he wrote on the plan stands under its version, and there once when it can be read again."""
    page, directory = plans
    _go(page, "plans", "alpha")
    page.locator('#comment-list [data-decision-say-ta="alpha-open-1"]').fill(WORDS)
    _type_gf(page, GENERAL)
    pattern = LIST if "list" in plan else PLAN
    _reload_without(page, pattern)
    _look(page, "review", pattern == PLAN)  # without the list of plans the Review is the only tab
    expect(page.locator("#vrail-body-review .vrow").first).to_be_visible()
    going = [WORDS]  # a card's words are counted without its plan, general feedback is not
    if plan != "has not come yet":
        _comes(page, pattern)
        _look(page, "review", True)
        going.append(GENERAL)
    rows._shows(page, str(len(going)))
    page.route(NOW, lambda route: route.abort())
    page.evaluate("() => document.querySelector('#send-btn').click()")
    expect(page.locator("#round-submit-btn")).to_be_enabled()
    page.locator("#round-submit-btn").evaluate("b => b.click()")
    page.wait_for_function("() => !document.getElementById('round-confirm-backdrop').classList.contains('vis')")
    assert sorted(it["answer"] for it in _rounds(directory)[-1]["receipt"]) == sorted(going)
    lines = page.locator('#vrail-body-plans .vitem[data-version="v2"] .vact li')
    says = lambda: sorted(text.split(" → ")[1] for text in lines.evaluate_all("els => els.map(e => e.childNodes[0].textContent.trim())") if WORDS in text)  # noqa: E731
    expect(lines).to_have_count(len(going))
    assert says() == sorted(going)
    page.unroute(NOW)
    rows._polls(page, 2)
    assert says() == sorted(going) and page.locator("#vrail-body-plans").inner_text().count(WORDS) == len(going)


@WIDTHS
@pytest.mark.parametrize("late", [False, True])
def test_a_new_plan_version_leaves_no_state_blank(plans, width, late):  # noqa: F811
    """"All tabs" on the Review; the plan gets a version. The answer that brings it knows the states, so they stand there with it."""
    page, directory = plans
    if late:
        _go(page, "plans", "alpha")
        _type_gf(page, WORDS)
        _reload_without(page, PLAN)
    _look(page, "review", True)
    versions = page.locator("#vrail-body-plans .vrow")
    expect(versions).to_have_count(2)
    if late:
        _comes(page, PLAN)  # its two open questions stand on the version he would see, and that is known only now
        expect(page.locator('#vrail-body-plans .vitem[data-version="v2"] .vrow-badge')).to_have_text("2", timeout=2000)  # without another check
    publish_plan_revision(directory, "alpha", "<h1>alpha 3</h1><p>Plan.</p>", title="Alpha", section="tracking")
    _poll(page)
    expect(versions).to_have_count(3)
    page.wait_for_timeout(300)
    expect(page.locator("#vrail-body-plans.is-blank")).to_have_count(0, timeout=100)
