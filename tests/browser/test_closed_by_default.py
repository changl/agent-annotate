"""#40128: a visit reads and draws the old cards only after a press. FLD: 27,000 cards, 50 MB and 950 MB of memory for a tab
that remembered Earlier feedback as open. A link to an old card, and words typed on one, bring that card alone."""

import json

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_page_budget import _long_history
from test_send_small_fix import _page

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
EARLIER = '#comment-list .sec-hdr[data-section-toggle="earlier"]'
NEEDS = '#comment-list .sec-hdr[data-section-toggle="needs"]'
REMEMBERED = json.dumps({"needs": False, "earlier": True})
WORDS = "Words on an old card, not sent"
expect = playwright.expect


@pytest.fixture
def visit(tmp_path, monkeypatch, request):
    """(a new visit: its page and the reads of the list it makes, the address). `keep`: what the device remembers."""
    def with_history(path):
        directory = _page(path)
        _long_history(directory, 60)  # old-0 to old-59 on v0, every second one archived
        return directory
    monkeypatch.setattr(rows, "_page", with_history)
    with rows._computers(tmp_path, monkeypatch, request.getfixturevalue("width")) as (computer, _directory, base, _sends):
        def opened(address="", keep=None, before=None):
            page = computer()
            page.evaluate("keep => { for (const [k, v] of Object.entries(keep)) localStorage.setItem(k, v); }", keep or {})
            page.goto("about:blank")
            reads = []
            page.on("request", lambda r: "comments.json" in r.url and reads.append(r.url.split("comments.json")[1]))
            if before:
                before(page)
            page.goto(base + address, wait_until="networkidle")
            ready(page)
            feedback(page)
            return page, reads
        yield opened


def _whole(reads):
    return [r for r in reads if "view=poll" in r or "view=changed" in r]


def _open(page):
    page.locator(EARLIER).click()
    page.wait_for_function("() => !AnnotateDocs.store().partial && document.querySelectorAll('#sec-body-earlier .citem').length >= 59")


@WIDTHS
def test_a_visit_never_opens_the_old_cards_by_memory(visit, width):
    page, reads = visit(keep={"annotate:sections": REMEMBERED})
    expect(page.locator(EARLIER)).to_have_attribute("aria-expanded", "false")
    expect(page.locator(NEEDS)).to_have_attribute("aria-expanded", "false")  # the other sections as he left them
    page.evaluate("() => AA.send.open()")
    page.wait_for_timeout(500)
    assert page.evaluate("() => AnnotateDocs.store().partial") and page.evaluate("() => AA.rail.tab") == "feedback"
    assert page.locator('[data-sum-rest][aria-expanded="true"]').count() == 0
    assert reads and not _whole(reads), reads
    page.evaluate("() => AA.send.close()")

    feedback(page)
    _open(page)  # one press
    assert _whole(reads)
    page.locator(NEEDS).click()
    assert json.loads(page.evaluate("() => localStorage.getItem('annotate:sections')")) == {"needs": True}
    del reads[:]
    page.reload(wait_until="networkidle")
    ready(page)
    expect(page.locator(EARLIER)).to_have_attribute("aria-expanded", "false")
    assert reads and not _whole(reads), reads


@WIDTHS
def test_a_link_to_an_old_card_reads_that_card(visit, width):
    page, reads = visit("#view=review&feedback=old-4")
    expect(page.locator('#comment-list [data-comment-id="old-4"].hl')).to_be_visible()
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v0")  # the version it stands on
    assert page.locator('#comment-list [data-comment-id^="old-"]').count() == 1
    assert [r for r in reads if "also=old-4" in r] and not _whole(reads), reads
    page.locator("[data-load-version]").click()
    expect(page.locator('#comment-list [data-comment-id="old-6"]')).to_have_count(1)
    expect(page.locator("[data-load-version]")).to_have_count(0)
    assert _whole(reads) and page.locator('#comment-list [data-comment-id="old-4"]').count() == 1


@WIDTHS
@pytest.mark.parametrize("tab", ["open", "new"])
@pytest.mark.parametrize("address", ["feedback=old-8", "feedback=old-8&v=v0"], ids=["alone", "with-version"])
def test_a_link_opens_its_card_in_an_open_tab_and_in_a_new_one(visit, width, tab, address):
    page, reads = visit("" if tab == "open" else "#view=review&" + address)
    if tab == "open":
        page.evaluate("a => { location.hash = a; }", "#view=review&" + address)
    expect(page.locator('#comment-list [data-comment-id="old-8"].hl')).to_be_visible()
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v0")
    rows._polls(page, 2)
    assert page.locator('#comment-list [data-comment-id^="old-"]').count() == 1 and page.locator("[data-load-version]").count() == 1
    assert not _whole(reads), reads


@WIDTHS
@pytest.mark.parametrize("tab", ["open", "new"])
@pytest.mark.parametrize("version", ["", "&v=v0"], ids=["alone", "with-version"])
def test_a_link_to_a_card_that_does_not_exist_follows_the_address(visit, width, tab, version):
    page, reads = visit("" if tab == "open" else "#view=review&feedback=nowhere" + version)
    if tab == "open":
        page.evaluate("a => { location.hash = a; }", "#view=review&feedback=nowhere" + version)
    if version:  # the version in the address, with its cards, as without a link
        expect(page.locator("#content-frame")).to_have_attribute("data-version", "v0")
        page.wait_for_function("() => AnnotateDocs.findComment('old-6')")
    rows._polls(page, 2)
    assert page.locator("#comment-list .hl").count() == 0 and page.locator("[data-load-version]").count() == 0
    if not version:
        expect(page.locator("#content-frame")).to_have_attribute("data-version", "v1")
        assert not _whole(reads), reads


@WIDTHS
@pytest.mark.parametrize("version", ["", "&v=v0"], ids=["alone", "with-version"])
def test_a_link_followed_in_an_open_page_waits_for_its_card(visit, width, version):
    page, reads = visit()
    page.route("**/comments.json?view=page&also=*", lambda route: route.abort(), times=1)
    page.evaluate("() => { location.hash = '#view=review&feedback=old-8" + version + "'; }")
    page.wait_for_timeout(500)
    assert page.locator('#comment-list [data-comment-id="old-8"]').count() == 0
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v1")  # nothing moves until it is there
    rows._polls(page, 1)  # the next poll asks again
    expect(page.locator('#comment-list [data-comment-id="old-8"].hl')).to_be_visible()
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v0")
    assert not _whole(reads), reads


ALL = "() => !AnnotateDocs.store().partial && document.querySelectorAll('#sec-body-earlier .citem').length >= 58"


@WIDTHS
def test_words_on_an_old_card_bring_that_card_alone(visit, width):
    page, reads = visit(keep={"annotate:sections": REMEMBERED, "annotate:drafts:/:review": json.dumps({"say:old-2": WORDS})})
    box = page.locator('#comment-list [data-decision-say-ta="old-2"]')
    expect(box).to_have_value(WORDS)
    assert page.locator('#comment-list [data-comment-id^="old-"]').count() == 1
    assert not _whole(reads), reads
    page.locator(EARLIER).click()
    page.wait_for_function(ALL)
    expect(box).to_have_value(WORDS)
    assert WORDS in page.evaluate("() => localStorage.getItem('annotate:drafts:/:review')")


@WIDTHS
def test_words_on_an_archived_card_open_earlier_feedback_with_that_card(visit, width):
    # It has no box any more: its words are listed under "Typed on this device".
    page, reads = visit(keep={"annotate:sections": REMEMBERED, "annotate:drafts:/:review": json.dumps({"old-3": WORDS})})
    expect(page.locator('#sec-body-earlier [data-comment-id="old-3"]')).to_be_visible()
    assert page.locator('#comment-list [data-comment-id^="old-"]').count() == 1
    assert not _whole(reads), reads
    page.locator('#sec-body-earlier [data-section-toggle="earlier"]').click()
    page.wait_for_function(ALL)
    assert page.locator('#sec-body-earlier [data-section-toggle="earlier"]').count() == 0
    assert WORDS in page.evaluate("() => localStorage.getItem('annotate:drafts:/:review')")
