"""agent-annotate-0bqr: words typed on a plan that cannot be read when the page opens, and comes with a later check."""
import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_draft_document_keys import _type_gf
from test_one_number_per_send import _kept
from test_other_plan import WIDTHS, WORDS, _drafts, _go, _hold, _wait_for, plans  # noqa: F401
from test_send_small_fix import _open_send, _rounds

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
expect = playwright.expect


@WIDTHS
@pytest.mark.parametrize("read", ["api/categories", "api/plans/alpha"])
def test_words_on_a_plan_that_comes_late_are_in_send(plans, width, read):  # noqa: F811
    """The list of plans, or the plan itself, fails when the page opens and comes with a later check. Until
    then his words are named with the reason and the number is what goes; then they are counted without a press or a visit."""
    page, directory = plans
    general = WORDS + ", all of it"
    _go(page, "plans", "alpha")
    page.locator('#comment-list [data-decision-say-ta="alpha-open-1"]').fill(WORDS)
    _type_gf(page, general)
    _go(page, "review")
    rows._shows(page, "2")
    fails, asked = f"**/{read}*", []
    page.route(fails, lambda route: (asked.append(1), route.fulfill(status=503, body="")))
    page.reload(wait_until="networkidle")
    ready(page)
    asked.clear()
    rows._polls(page, 4)
    if read == "api/plans/alpha":
        assert len(asked) == 1  # not again with every check
        why, now, waits = "Typed on the plan “Alpha”, which could not be loaded yet. Your words are kept; they come as soon as it loads.", "1", [general]
    else:
        why, now, waits = "Typed on a plan. The list of plans could not be loaded yet; your words are kept.", "0", [WORDS, general]
    rows._shows(page, now)
    expect(page.locator("#round-bar-sub" if width == 390 else "#send-note")).to_have_text("A plan is not loaded yet; your text is kept")
    _open_send(page, width)  # with nothing else to send too: he can see why
    rows._shows(page, now, "#sum-send-n")
    assert sorted(_kept(page)) == [[why, text] for text in waits] and page.locator("#round-submit-btn").is_disabled() == (now == "0")
    page.unroute(fails)
    page.wait_for_timeout(5000)
    rows._polls(page, 1)
    for at in ("#sum-send-n", "#send-count"):
        rows._shows(page, "2", at)
    assert _kept(page) == [] and page.locator("#sum-list").inner_text().count(WORDS) == 2 - (page.locator("#sum-gf-ta").input_value() == general)
    assert page.evaluate("() => AnnotateDocs.viewDoc()") == "review"
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.getElementById('round-confirm-backdrop').classList.contains('vis')")
    assert sorted(x["answer"] for x in _rounds(directory)[-1]["receipt"]) == [WORDS, general]


@WIDTHS
def test_a_press_and_a_send_do_not_wait_for_a_late_plan(plans, width):  # noqa: F811
    """On a slow line that read takes seconds, and he works on the Review meanwhile."""
    page, directory = plans
    _go(page, "plans", "alpha")
    _type_gf(page, WORDS)
    _go(page, "review")
    page.route("**/api/plans/alpha*", lambda route: route.fulfill(status=503, body=""))
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    page.unroute("**/api/plans/alpha*")
    kept, let_go = _hold(page, "**/api/plans/alpha*")
    page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
    _wait_for(page, kept)
    card = page.locator("#comment-list .citem:has(.decision-btn)").first
    said = card.get_attribute("data-comment-id")
    card.locator(".decision-btn").first.click()
    expect(page.locator(f'#comment-list [data-section="ready"] [data-comment-id="{said}"]')).to_have_count(1, timeout=2000)
    rows._shows(page, "1")
    _open_send(page, width)
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.getElementById('round-confirm-backdrop').classList.contains('vis')", timeout=5000)
    assert len(_rounds(directory)[-1]["receipt"]) == 1 and page.evaluate("() => AnnotateDocs.version('plans')") is None
    let_go()
    rows._shows(page, "1")
    assert page.evaluate("() => AnnotateDocs.version('plans')") == "v2" and len(kept) == 1


@WIDTHS
@pytest.mark.parametrize("he", ["opens another plan", "presses Refresh"])
def test_what_he_does_while_a_late_plan_is_read_loses_nothing(plans, width, he):  # noqa: F811
    page, _directory = plans
    _go(page, "plans", "alpha")
    _type_gf(page, WORDS)
    _go(page, "review")
    page.route("**/api/plans/alpha*", lambda route: route.fulfill(status=503, body=""))
    page.reload(wait_until="networkidle")
    ready(page)
    page.unroute("**/api/plans/alpha*")
    kept, let_go = _hold(page, "**/api/plans/alpha*")
    page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
    _wait_for(page, kept)
    if he == "presses Refresh":
        for _ in range(3):
            page.locator("#aa-fresh").click()
            expect(page.locator("#aa-fresh.is-checking")).to_have_count(0)
            page.wait_for_timeout(300)
    else:
        _go(page, "plans", "beta")
        _type_gf(page, "Other words, for Beta")
    assert len(kept) == 1  # one request at a time
    let_go()
    rows._polls(page, 1)
    if he == "opens another plan":
        assert page.evaluate("() => [AnnotateDocs.viewDoc(), AnnotateDocs.planId(), AnnotateDocs.version('plans')]") == ["plans", "beta", "v2"]
        assert page.locator("#gf-ta").input_value() == "Other words, for Beta"
        assert _drafts(page) == {"plan:alpha": {"gf": WORDS}, "plan:beta": {"gf": "Other words, for Beta"}}
    else:
        assert _drafts(page) == {"plan:alpha": {"gf": WORDS}}
    rows._shows(page, "1")
    _go(page, "plans", "alpha")
    assert page.locator("#gf-ta").input_value() == WORDS
    rows._shows(page, "1")


@WIDTHS
@pytest.mark.parametrize("older", ["the reply", "the list"])
def test_the_words_go_to_the_newest_version_when_reply_and_list_differ(plans, width, older):  # noqa: F811
    """Review 48: v3 comes out while the late read is on its way. A plan loaded in time follows the list to v3, so this one does too."""
    page, directory = plans
    _go(page, "plans", "alpha")
    _type_gf(page, WORDS)
    _go(page, "review")
    page.route("**/api/plans/alpha*", lambda route: route.fulfill(status=503, body=""))
    page.reload(wait_until="networkidle")
    ready(page)
    page.unroute("**/api/plans/alpha*")
    held = []
    page.route("**/api/plans/alpha*", lambda route: route.continue_() if held else held.append((route, route.fetch())))  # the first reply: v2
    named = "() => AnnotateDocs.plans().find(p => p.id === 'alpha').current"
    page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
    _wait_for(page, held)
    if older == "the list":
        page.route("**/api/categories*", lambda route: route.fulfill(status=503, body=""))
    publish_plan_revision(directory, "alpha", "<h1>alpha 3</h1><p>Plan.</p>", title="Alpha", section="tracking")
    rows._polls(page, 2)
    route, answer = held[0]
    if older == "the list":
        assert page.evaluate(named) == "v2"
        route.continue_()  # answered now: v3
        rows._shows(page, "1")
        assert page.evaluate("() => AnnotateDocs.version('plans')") == "v3"
        page.unroute("**/api/categories*")
    else:
        assert page.evaluate(named) == "v3"
        route.fulfill(response=answer)
        page.wait_for_timeout(300)
    rows._polls(page, 2)  # at once, not after a longer wait: nothing was broken
    rows._shows(page, "1")
    assert [page.evaluate(named), page.evaluate("() => AnnotateDocs.version('plans')")] == ["v3", "v3"]
    _open_send(page, width)
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.getElementById('round-confirm-backdrop').classList.contains('vis')")
    stored = json.loads((directory / "comments.json").read_text())["anchors"]
    assert [at for at, items in stored.items() for c in items if c["text"] == WORDS] == ["general:v3"]


@WIDTHS
@pytest.mark.parametrize("first", ["the late reply", "the reply of his visit"])
@pytest.mark.parametrize("list_says", ["v2", "v3"])
def test_a_visit_makes_its_own_read_and_keeps_what_it_brings(plans, width, list_says, first):  # noqa: F811
    """Review 48: v3 comes out while the late read, answered with v2, is on its way, and he opens the plan himself."""
    page, directory = plans
    _go(page, "plans", "alpha")
    _type_gf(page, WORDS)
    _go(page, "review")
    page.route("**/api/plans/alpha*", lambda route: route.fulfill(status=503, body=""))
    page.reload(wait_until="networkidle")
    ready(page)
    page.unroute("**/api/plans/alpha*")
    held = []  # the late read, then his
    page.route("**/api/plans/alpha*", lambda route: held.append((route, route.fetch())) if len(held) < 2 else route.continue_())
    page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
    _wait_for(page, held)
    if list_says == "v2":
        page.route("**/api/categories*", lambda route: route.fulfill(status=503, body=""))
    publish_plan_revision(directory, "alpha", "<h1>alpha 3</h1><p>Plan.</p>", title="Alpha", section="tracking")
    rows._polls(page, 2)
    assert page.evaluate("() => AnnotateDocs.plans().find(p => p.id === 'alpha').current") == list_says
    page.evaluate("() => { AA.go({ view: 'plans', plan: 'alpha' }); }")
    page.wait_for_timeout(500)
    assert len(held) == 2  # his visit asks for itself
    for route, answer in held if first == "the late reply" else held[::-1]:
        route.fulfill(response=answer)
        page.wait_for_timeout(500)
        if answer is held[0][1] and first == "the late reply":  # the Review is still in the frame: nothing goes yet
            assert page.evaluate("() => AnnotateDocs.version('plans')") is None and page.locator("#content-frame").get_attribute("data-doc") == "review"
            rows._shows(page, "0")
    page.unroute("**/api/categories*")
    rows._polls(page, 1)
    ready(page)
    assert page.evaluate("() => [AnnotateDocs.viewDoc(), AnnotateDocs.version('plans')]") == ["plans", "v3"]
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v3")
    rows._shows(page, "1")
    _open_send(page, width)
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.getElementById('round-confirm-backdrop').classList.contains('vis')")
    stored = json.loads((directory / "comments.json").read_text())["anchors"]
    assert [at for at, items in stored.items() for c in items if c["text"] == WORDS] == ["general:v3"]


@WIDTHS
def test_a_late_reply_is_not_left_for_a_later_visit(plans, width):  # noqa: F811
    """He goes to a second plan that cannot be read either: the reply about the first one is nobody's then."""
    page, directory = plans
    for plan in ("alpha", "beta"):
        _go(page, "plans", plan)
        _type_gf(page, f"{WORDS}, {plan}")
    _go(page, "review")
    broken = lambda route: route.fulfill(status=503, body="")  # noqa: E731
    page.route("**/api/plans/*", broken)
    page.reload(wait_until="networkidle")
    ready(page)
    held = []
    page.route("**/api/plans/alpha*", lambda route: route.continue_() if held else held.append((route, route.fetch())))
    page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
    _wait_for(page, held)
    page.evaluate("() => { AA.go({ view: 'plans', plan: 'beta' }); }")
    page.wait_for_timeout(700)
    assert page.evaluate("() => [AnnotateDocs.planId(), AnnotateDocs.version('plans')]") == ["beta", None]
    route, answer = held[0]
    route.fulfill(response=answer)  # about Alpha: v2
    page.wait_for_timeout(500)
    publish_plan_revision(directory, "alpha", "<h1>alpha 3</h1><p>Plan.</p>", title="Alpha", section="tracking")
    page.unroute("**/api/plans/*", broken)
    rows._polls(page, 2)
    _go(page, "plans", "alpha")
    assert page.evaluate("() => AnnotateDocs.version('plans')") == "v3" and page.locator("#gf-ta").input_value() == f"{WORDS}, alpha"


@WIDTHS
@pytest.mark.parametrize("late", ["the late read is on its way", "no late read is on its way"])
def test_a_visit_whose_read_fails_recovers_without_a_press(plans, width, late):  # noqa: F811
    """Review 48: the plan he opened comes with a later check: its document, its version and his words in Send."""
    page, directory = plans
    _go(page, "plans", "alpha")
    _type_gf(page, WORDS)
    _go(page, "review")
    broken = lambda route: route.fulfill(status=503, body="")  # noqa: E731
    page.route("**/api/plans/alpha*", broken)
    page.reload(wait_until="networkidle")
    ready(page)
    held = []
    if late == "the late read is on its way":
        page.route("**/api/plans/alpha*", lambda route: route.fallback() if held else held.append((route, route.fetch())))
        page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
        _wait_for(page, held)
    page.evaluate("() => { AA.go({ view: 'plans', plan: 'alpha' }); }")
    page.wait_for_function("() => document.getElementById('content-frame').dataset.doc === 'plans'")
    assert page.evaluate("() => AnnotateDocs.version('plans')") is None
    page.unroute("**/api/plans/alpha*", broken)
    for route, answer in held:
        route.fulfill(response=answer)
    if not held:
        page.wait_for_timeout(5000)
        rows._polls(page, 1)
    rows._shows(page, "1")
    assert page.evaluate("() => [AnnotateDocs.viewDoc(), AnnotateDocs.version('plans')]") == ["plans", "v2"]
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v2")
    expect(page.frame_locator("#content-frame").locator("h1")).to_have_text("alpha 2")
    assert page.locator("#gf-ta").input_value() == WORDS
    _open_send(page, width)
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.getElementById('round-confirm-backdrop').classList.contains('vis')")
    stored = json.loads((directory / "comments.json").read_text())["anchors"]
    assert [at for at, items in stored.items() for c in items if c["text"] == WORDS] == ["general:v2"]
