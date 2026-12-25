"""Review 30: cards, counts and words belong to the plan they were asked or written for, whatever is selected when the answer comes."""
import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_earlier_pages import EARLIER, WIDTHS
from test_keep_drafts import _directory, _publish_v2, _session
from test_page_budget import _long_history
from test_send_small_fix import _open_send
from test_sure_saves import POSTS, Line

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
expect = playwright.expect
N = 60  # settled cards on the first version of each plan: two pages of 50
WORDS = "Words for Beta alone"


@pytest.fixture
def plans(tmp_path, width):
    """(the page, its directory). Alpha is the plan the page opens with."""
    directory = _directory(tmp_path)
    _long_history(directory, 85)
    for plan in ("alpha", "beta"):
        for n in (1, 2):
            publish_plan_revision(directory, plan, f"<h1>{plan} {n}</h1><p>Plan.</p>", title=plan.title(), section="tracking" if plan == "alpha" else None)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    for plan in ("alpha", "beta"):
        base = {"category": "plans", "doc": f"plan:{plan}", "author": "agent:old", "replies": [], "text": "A question."}
        options = [{"id": "accept", "label": "Yes"}]
        for n in range(N):
            when = f"2026-08-{1 + n // 24:02}T{n % 24:02}:00:00Z"
            store["anchors"][f"s:{plan}{n}"] = [{**base, "id": f"{plan}-{n}", "anchor_id": f"s:{plan}{n}", "version": "v1", "status": "addressed_by_agent", "created_at": when,
                                                "decision_request": {"prompt": f"{plan} {n}?", "options": options}, "decision": {"verdict": "accept", "ts": when, "by": "reviewer@example.com"}}]
        for n in (1, 2):
            store["anchors"][f"s:{plan}-open-{n}"] = [{**base, "id": f"{plan}-open-{n}", "anchor_id": f"s:{plan}-open-{n}", "version": "v2", "status": "open", "created_at": "2026-09-02T00:00:00Z",
                                                      "decision_request": {"prompt": f"{plan} open {n}?", "options": options}}]
    path.write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, _base, _restart):
        page.set_viewport_size({"width": width, "height": 960})
        page.set_default_timeout(15000)
        page.reload(wait_until="networkidle")
        ready(page)
        feedback(page)
        yield page, directory


def _go(page, view, plan=None):
    page.evaluate("([view, plan]) => { AA.go(plan ? { view, plan } : { view }); }", [view, plan])
    page.wait_for_function("([view, plan]) => AnnotateDocs.viewDoc() === view && (!plan || AnnotateDocs.planId() === plan)", arg=[view, plan])
    ready(page)
    feedback(page)
    page.wait_for_timeout(400)


def _counts(page):
    """The cards of each document, here and left out; the same for the questions of the Send window; the number on the section on screen."""
    return page.evaluate("""() => { const store = AnnotateDocs.store(), all = {}, rest = {};
        for (const [at, left] of Object.entries(store.omitted).sort()) { all[at] = left.earlier; rest[at] = left.rest; }
        for (const area of ['anchors', 'archived']) for (const items of Object.values(store[area] || {})) for (const c of items) {
          const at = c.doc || 'review';
          all[at]++;
          if (area === 'anchors' && c.decision_request && !['archived', 'resolved_in_version'].includes(c.status)) rest[at]++;
        }
        return [all, rest, document.querySelector('#comment-list .sec-earlier .badge')?.textContent]; }""")


def _hold(page, pattern):
    """The answers to these reads wait until `let_go()`."""
    kept, open_ = [], []
    page.route(pattern, lambda route: route.continue_() if open_ else kept.append(route))

    def let_go():
        open_.append(True)
        for route in kept:
            route.continue_()
        page.wait_for_timeout(700)
    return kept, let_go


def _wait_for(page, kept):
    for _ in range(200):
        if kept:
            return
        page.wait_for_timeout(50)
    raise AssertionError("nothing was asked")


def _whole_plan(page, plan):
    """Its Earlier feedback, read to the end, has each of its cards once and no other."""
    if page.locator(EARLIER).get_attribute("aria-expanded") == "false":
        page.locator(EARLIER).click()
    page.locator("#sec-body-earlier .citem").first.wait_for()
    seen = {}
    for _ in range(80):
        for cid in page.evaluate("() => [...document.querySelectorAll('#sec-body-earlier .citem')].map(e => e.dataset.commentId)"):
            seen[cid] = seen.get(cid, 0) + 1
        now = page.evaluate("() => [...document.querySelectorAll('#sec-body-earlier .citem')].map(e => e.dataset.commentId)")
        assert len(now) == len(set(now))
        if page.evaluate("() => { const b = document.getElementById('drawer-body'), was = b.scrollTop; b.scrollTop += 800; return b.scrollTop === was; }") and page.locator("#sec-body-earlier [role=status]").count() == 0:
            break
        page.wait_for_timeout(80)
    assert set(seen) == {f"{plan}-{n}" for n in range(N)}, set(seen) ^ {f"{plan}-{n}" for n in range(N)}


@WIDTHS
def test_a_late_page_of_another_plan_changes_no_count(plans, width):
    page, _directory = plans
    before = _counts(page)
    assert before[0]["plan:alpha"] == before[0]["plan:beta"] == N + 2 and before[2] == "85"
    _go(page, "plans", "alpha")
    kept, let_go = _hold(page, "**/comments.json?view=old*alpha*")
    page.locator(EARLIER).click()
    _wait_for(page, kept)
    _go(page, "plans", "beta")
    let_go()
    assert _counts(page)[0] == before[0]
    _go(page, "review")
    for _ in range(3):
        assert _counts(page) == before
        rows._polls(page, 1)
    _go(page, "plans", "alpha")
    _whole_plan(page, "alpha")
    _go(page, "plans", "beta")
    _whole_plan(page, "beta")
    _go(page, "review")
    assert _counts(page) == before


@WIDTHS
def test_a_late_search_answer_of_another_plan_changes_no_count(plans, width):
    page, _directory = plans
    before = _counts(page)
    _go(page, "plans", "alpha")
    page.locator(EARLIER).click()
    page.locator("#sec-body-earlier .citem").first.wait_for()
    kept, let_go = _hold(page, "**/comments.json?view=old*alpha*q=*")
    page.locator("#earlier-search").fill("alpha 3")
    _wait_for(page, kept)
    _go(page, "plans", "beta")
    let_go()
    assert page.locator('#comment-list [data-comment-id^="alpha-"]').count() == 0
    _go(page, "review")
    rows._polls(page, 2)
    assert _counts(page) == before


@WIDTHS
def test_cards_of_a_plan_let_go_on_another_plan_change_no_count(plans, width):
    page, _directory = plans
    before = _counts(page)
    _go(page, "plans", "alpha")
    page.locator(EARLIER).click()
    page.locator("#sec-body-earlier .citem").first.wait_for()
    _go(page, "plans", "beta")
    for _ in range(2):  # opened or closed, then the other way: closing lets go of every plan's pages
        page.locator(EARLIER).click()
        page.wait_for_timeout(500)
    rows._polls(page, 1)
    assert _counts(page)[0] == before[0]
    _go(page, "review")
    rows._polls(page, 2)
    assert _counts(page) == before


@WIDTHS
def test_a_late_answer_about_the_revisions_of_another_plan_changes_nothing(plans, width):
    page, directory = plans
    _go(page, "plans", "alpha")
    kept, let_go = _hold(page, "**/api/plans/alpha*")
    publish_plan_revision(directory, "alpha", "<h1>alpha 3</h1><p>Plan.</p>", title="Alpha", section="tracking")
    page.evaluate("() => { document.dispatchEvent(new Event('visibilitychange')); }")
    _wait_for(page, kept)
    _go(page, "plans", "beta")
    let_go()
    assert page.evaluate("() => [AnnotateDocs.version('plans'), AnnotateDocs.olderShown('plans')]") == ["v2", False]  # Alpha's third revision is not Beta's


def _note(page, card):
    opener = page.locator(f'#comment-list [data-comment-id="{card}"] [data-action="open-card"]')
    if opener.count():
        opener.click()
    page.locator(f'#comment-list [data-decision-say-ta="{card}"]').fill(WORDS)
    page.locator(f'#comment-list [data-comment-id="{card}"] [data-note-action="add"]').first.click()


def _refused(page):
    """From now on the server refuses; until every save this device holds has heard it."""
    page.context.route(POSTS, lambda route: route.fallback() if route.request.method == "GET" else
                       route.fulfill(status=409, content_type="application/json", body='{"error":"refused"}'))
    page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=40000)
    page.wait_for_timeout(500)


def _a_send_waits(page, width, box='#comment-list [data-decision-say-ta="beta-open-2"]'):
    """A Send of a text in `box` on Beta waits for the save of another; after ten seconds the page is free."""
    line = Line(page.context)
    _go(page, "plans", "beta")
    line.how = "dead"
    _note(page, "beta-open-1")
    line.wait(page, 1)
    if box == "#gf-ta" and not page.locator(box).is_visible():
        page.locator("#general-feedback-toggle").click()
    page.locator(box).fill(WORDS)
    _open_send(page, width)
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !AA.send.locked() && !document.body.querySelector(':scope > [inert]')", timeout=20000)
    page.evaluate("() => { if (AA.send.isOpen()) AA.send.close(); }")
    return line


@WIDTHS
@pytest.mark.parametrize("since", ["nothing", "other-words-in-another-tab"])
def test_a_waiting_send_takes_the_words_of_the_press_after_another_plan_and_back(plans, width, since):
    page, directory = plans
    line = _a_send_waits(page, width)
    if since != "nothing":
        other = page.context.new_page()
        other.set_viewport_size({"width": width, "height": 960})
        other.goto(page.url, wait_until="networkidle")
        ready(other)
        feedback(other)
        _go(other, "plans", "beta")
        other.locator('#comment-list [data-decision-say-ta="beta-open-2"]').fill("Other words")
    _go(page, "plans", "alpha")
    _go(page, "plans", "beta")
    line.how = "good"
    for _ in range(600):
        card = json.loads((directory / "comments.json").read_text())["anchors"]["s:beta-open-2"][0]
        if card.get("decision"):
            break
        page.wait_for_timeout(50)
    assert card["decision"]["text"] == WORDS
    page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=40000)
    page.wait_for_timeout(1500)
    left = {} if since == "nothing" else {"plan:beta": {"say:beta-open-2": "Other words"}}
    for _ in range(2):  # a redraw reads the box on screen back into its draft
        page.evaluate("() => AnnotateDocs.reload()")
        page.wait_for_timeout(800)
    if left:
        box = page.locator('#comment-list [data-decision-say-ta="beta-open-2"]')
        assert box.is_visible() and box.input_value() == "Other words"
    assert _drafts(page) == left


@WIDTHS
def test_the_same_words_typed_anew_during_a_send_stay(plans, width):
    """Another text with the same words: the Send that waits takes the one of the press, and the box keeps the new one."""
    page, directory = plans
    line, box = _a_send_waits(page, width, "#gf-ta"), page.locator("#gf-ta")
    feedback(page)
    for words in ("", WORDS):
        box.fill(words)
    line.how = "good"
    for _ in range(600):
        went = [c for aid, items in json.loads((directory / "comments.json").read_text())["anchors"].items() if aid.startswith("general:") for c in items if c["text"] == WORDS]
        if went:
            break
        page.wait_for_timeout(50)
    page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=40000)
    page.wait_for_timeout(1500)
    assert len(went) == 1 and box.input_value() == WORDS and _drafts(page) == {"plan:beta": {"gf": WORDS}}


def _drafts(page):
    return page.evaluate("() => Object.fromEntries(Object.entries(localStorage).filter(([k, v]) => k.startsWith('annotate:drafts:') && v.length > 2).map(([k, v]) => [k.split(':').slice(3).join(':'), JSON.parse(v)]))")


@WIDTHS
@pytest.mark.parametrize("then", ["reload", "another-plan-and-back"])
def test_refused_words_return_to_the_plan_they_were_written_on(plans, width, then):
    page, _directory = plans
    line = Line(page.context)
    _go(page, "plans", "beta")
    line.how = "dead"
    _note(page, "beta-open-1")
    line.wait(page, 1)
    if then == "reload":  # on the Review: Alpha is the plan that is selected then
        page.evaluate("() => { location.hash = '#view=review'; }")
        page.reload(wait_until="networkidle")
        ready(page)
        feedback(page)
        assert page.evaluate("() => AnnotateDocs.planId()") == "alpha"
        _refused(page)
        _go(page, "plans", "beta")
    else:
        _go(page, "plans", "alpha")
        _go(page, "plans", "beta")
        _refused(page)
    expect(page.locator('#comment-list [data-decision-say-ta="beta-open-1"]')).to_have_value(WORDS)
    assert _drafts(page) == {"plan:beta": {"say:beta-open-1": WORDS}}


@WIDTHS
def test_words_a_send_saves_keep_their_plan_when_he_goes_to_another(plans, width):
    page, _directory = plans
    line = _a_send_waits(page, width)
    _go(page, "plans", "alpha")
    kept = []
    page.context.route("**/api/comments/beta-open-2/**", lambda route: kept.append(route))
    line.how = "good"
    for _ in range(400):
        if kept:
            break
        page.wait_for_timeout(50)
    docs = page.evaluate("() => Object.entries(localStorage).filter(([k]) => k.startsWith('annotate:saves:')).map(([, v]) => JSON.parse(v)).filter(s => s.card === 'beta-open-2').map(s => s.doc)")
    assert docs == ["plan:beta"]


@pytest.mark.parametrize("width", [1440], ids=["desk"])
@pytest.mark.parametrize("pressed", ["alpha", "review", "review-then-beta"])
def test_refresh_is_for_the_document_it_was_pressed_in(plans, tmp_path, width, pressed):
    """agent-annotate-gtuk: he presses it during a check and goes to Beta before the check ends. The press waits for
    the check in the Review, whose button names a version the page does not have yet; in Alpha it does not."""
    page, directory = plans
    review = pressed.startswith("review")
    frame, fresh, newer = page.locator("#content-frame"), page.locator("#aa-fresh"), page.locator("#aa-fresh .aa-fresh-v")

    def revise(plan):
        publish_plan_revision(directory, plan, f"<h1>{plan} 3</h1><p>Plan.</p>", title=plan.title())

    if review:
        _publish_v2(tmp_path, directory)
    else:
        _go(page, "plans", "alpha")
        revise("alpha")
    kept, let_go = _hold(page, "**/current.meta.json*" if review else "**/api/plans/alpha*")
    page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # a check starts
    _wait_for(page, kept)
    if review:
        page.wait_for_function("""() => { AnnotateDocs.renderHistoryInto('review');  // the store is read, the versions are not
            return document.querySelector('#aa-fresh .aa-fresh-v').textContent === 'v2'; }""")
    fresh.click()
    expect(page.locator("#aa-fresh.is-checking")).to_have_count(1 if review else 0)
    _go(page, "plans", "beta")
    expect(frame).to_have_attribute("data-version", "v2")
    revise("beta")
    if pressed == "review-then-beta":
        fresh.click()  # this one is for Beta
    let_go()
    expect(page.locator("#aa-fresh.is-checking")).to_have_count(0)
    if pressed == "review-then-beta":
        expect(frame).to_have_attribute("data-version", "v3")
        return
    rows._polls(page, 1)
    expect(newer).to_have_text("v3")
    page.wait_for_timeout(500)
    assert frame.get_attribute("data-plan") == "beta" and frame.get_attribute("data-version") == "v2"
    if pressed == "alpha":  # a plan opens on its latest revision: nothing newer to name
        _go(page, "plans", "alpha")
        expect(frame).to_have_attribute("data-version", "v3")
        expect(newer).to_be_hidden()
    else:
        _go(page, "review")
        expect(frame).to_have_attribute("data-version", "v1")
        expect(newer).to_have_text("v2")
        fresh.click()
        expect(frame).to_have_attribute("data-version", "v2")
