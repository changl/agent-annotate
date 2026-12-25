"""#40128: Earlier feedback and Not in this Send come 50 cards at a time, newest first, with a search answered by the server.

No step here reads the whole list. Only the cards near the screen are drawn or held, but never one with the reviewer's words
is taken away."""

import json
import subprocess
from pathlib import Path

import pytest
import test_send_window_rows as rows
from single_page import CHROME, feedback, ready
from test_keep_drafts import _directory, _session
from test_page_budget import _long_history
from test_send_small_fix import _page

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
N = 420
EARLIER = '#comment-list .sec-hdr[data-section-toggle="earlier"]'
expect = playwright.expect
STATE = """() => { const cards = Object.values(AnnotateDocs.store().anchors).concat(Object.values(AnnotateDocs.store().archived)).flat();
  return { partial: !!AnnotateDocs.store().partial, held: cards.filter(c => c.id.startsWith('old-')).length,
    drawn: [...document.querySelectorAll('#sec-body-earlier .citem')].map(e => e.dataset.commentId),
    pages: document.querySelectorAll('#sec-body-earlier .earlier-block').length, count: Number(document.querySelector('#comment-list .sec-earlier .badge').textContent) }; }"""


@pytest.fixture
def visit(tmp_path, monkeypatch, request):
    """(a new visit with Earlier feedback opened by a press, and the reads of the list it makes; the page's directory)."""
    def with_history(path):
        directory = _page(path)
        _long_history(directory, N)
        store = json.loads((directory / "comments.json").read_text())
        for area in ("anchors", "archived"):
            for items in store[area].values():
                for c in items:
                    if str(c["id"]).startswith("old-"):
                        n = int(c["id"][4:])
                        c["created_at"] = f"2026-08-{1 + n // 24:02}T{n % 24:02}:00:00Z"
                        c["decision"]["ts"] = c["created_at"]
                        if n % 60 == 7:
                            c["replies"].append({"author": "agent:old", "text": "See the Hotel list", "ts": c["created_at"]})
        (directory / "comments.json").write_text(json.dumps(store))
        meta = json.loads((directory / "current.meta.json").read_text())
        if not any(h["version"] == "v1" for h in meta["history"]):  # the way back to the newest version
            meta["history"].append({"version": "v1"})
            (directory / "current.meta.json").write_text(json.dumps(meta))
        return directory
    monkeypatch.setattr(rows, "_page", with_history)
    with rows._computers(tmp_path, monkeypatch, request.getfixturevalue("width")) as (computer, directory, base, sends):
        def opened(earlier=True, keep=None):
            page = computer()
            page.evaluate("keep => { for (const [k, v] of Object.entries(keep)) localStorage.setItem(k, v); }", keep or {})
            page.goto("about:blank")
            reads = []
            page.on("request", lambda r: "comments.json" in r.url and reads.append(r.url.split("comments.json")[1]))
            page.goto(base, wait_until="networkidle")
            ready(page)
            feedback(page)
            if earlier:
                page.locator(EARLIER).click()
                page.locator("#sec-body-earlier .citem").first.wait_for()
            return page, reads
        opened.directory, opened.base, opened.sends = directory, base, sends
        yield opened


def _whole(reads):
    return [r for r in reads if "view=poll" in r or "view=changed" in r]


def _down(page, pages):
    """Scrolls down until so many pages of 50 are listed."""
    for _ in range(120):
        page.evaluate("() => { const b = document.getElementById('drawer-body'); b.scrollTop += 1200; }")
        page.wait_for_timeout(60)
        if page.evaluate(STATE)["pages"] >= pages:
            return
    raise AssertionError(page.evaluate(STATE))


@WIDTHS
def test_cards_come_by_fifty_and_only_those_near_the_screen_stay(visit, width):
    page, reads = visit()
    page.wait_for_timeout(500)
    first = page.evaluate(STATE)
    assert first["partial"] and first["count"] >= N and 50 <= len(first["drawn"]) <= 150, first
    assert first["drawn"][:3] == [f"old-{N - 1}", f"old-{N - 2}", f"old-{N - 3}"]
    top = page.locator(f'#comment-list [data-comment-id="old-{N - 1}"]')
    expect(top).to_be_visible()

    _down(page, 8)
    page.wait_for_timeout(500)
    deep = page.evaluate(STATE)
    assert len(deep["drawn"]) <= 200 and deep["held"] <= 260 and deep["count"] == first["count"], deep
    assert top.count() == 0  # let go
    page.evaluate("() => document.querySelector('.earlier-top').scrollIntoView()")
    expect(top).to_be_visible()  # and read again
    assert page.evaluate(STATE)["pages"] >= deep["pages"]

    # To the very end: every card once, none missing.
    seen = set()
    for _ in range(400):
        now = page.evaluate(STATE)
        assert len(now["drawn"]) == len(set(now["drawn"]))
        seen |= set(now["drawn"])
        at_end = page.evaluate("() => { const b = document.getElementById('drawer-body'), was = b.scrollTop; b.scrollTop += 900; return b.scrollTop === was; }")
        page.wait_for_timeout(50)
        if at_end and page.locator("#sec-body-earlier [role=status]").count() == 0:
            break
    assert {f"old-{n}" for n in range(N)} <= seen
    assert not _whole(reads), _whole(reads)


@WIDTHS
@pytest.mark.parametrize("what", ["question", "edit", "note"])
def test_a_card_that_leaves_earlier_feedback_does_not_leave_the_page(visit, width, what):
    """Its page of 50 is read again without it: a question the agent opened again, words of the reviewer changed in another tab,
    or a note there from before notes had a time."""
    path, cid = visit.directory / "comments.json", "mine"

    def change(**fields):
        store = json.loads(path.read_text())
        store["anchors"]["s:mine"] = [{**(store["anchors"].get("s:mine") or [{}])[0], **fields}]
        path.write_text(json.dumps(store))
    when = "2026-08-30T00:00:00Z"  # newest of the old ones: on the first page
    change(id=cid, anchor_id="s:mine", version="v0", status="addressed_by_agent", created_at=when, replies=[{"author": "reviewer@example.com", "text": "Noted long ago."}] if what == "note" else [], text="Written long ago.", flagged_at=when,
           **({"author": "agent:old", "decision_request": {"prompt": "Which one?", "options": [{"id": "a", "label": "A"}]}, "decision": {"verdict": "accept", "by": "reviewer@example.com", "ts": when}}
              if what == "question" else {"author": "reviewer@example.com"} if what == "edit" else {"author": "agent:old"}))
    page, reads = visit()
    section, number = ("needs", "#tab-feedback-n") if what == "question" else ("ready", "#send-count")
    card = page.locator(f'#comment-list [data-comment-id="{cid}"]')
    here = page.locator(f'#comment-list [data-section="{section}"] [data-comment-id="{cid}"]')
    expect(page.locator(f'#sec-body-earlier [data-comment-id="{cid}"]')).to_have_count(1)
    before = int(page.locator(number).text_content() or 0)
    if what == "question":
        change(status="open", decision=None)
    else:
        other, _ = visit(earlier=False)
        assert other.request.put(f"{visit.base}api/comments/{cid}" + ("/replies/0" if what == "note" else ""), data={"text": "Written again, not sent."}).ok

    def stands():
        page.wait_for_timeout(700)
        assert page.evaluate("id => !!AnnotateDocs.findComment(id)", cid)
        expect(here).to_have_count(1)
        expect(card).to_have_count(1)
        expect(page.locator(number)).to_have_text(str(before + 1))

    def refresh():
        if width == 1440:
            page.locator("#aa-fresh").click()
        else:
            page.locator("#aa-fresh").dispatch_event("click")  # the feedback sheet covers it
    waits = []
    rows._polls(page, 1)
    if what == "note":  # its page of 50 goes before the Refresh, and the line is down: only the last check knows of the edit
        page.route("**/comments.json?view=page*", lambda route: route.abort())
        _down(page, 5)
        page.wait_for_timeout(700)
        page.evaluate("() => { document.querySelector('.earlier-top').scrollIntoView(); }")
    page.route("**/comments.json?view=old*", lambda route: waits.append(route))
    refresh()
    stands()
    page.unroute("**/comments.json?view=page*")
    assert waits  # its page of 50 is asked for again, and lands after the Refresh
    for route in list(waits):
        route.continue_()
    page.unroute("**/comments.json?view=old*")
    stands()
    page.locator(EARLIER).click()  # closed and opened: the whole list is drawn again
    stands()
    page.locator(EARLIER).click()
    stands()
    _down(page, 4)  # away, and back
    page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
    rows._polls(page, 1)
    stands()
    page.evaluate("() => AnnotateDocs.reload()")  # a second Refresh
    stands()
    assert not _whole(reads), _whole(reads)


ODD = {"reply-text": {"replies": ["hi"]}, "reply-null": {"replies": [None, "hi"]}, "replies-text": {"replies": "hi"}, "replies-number": {"replies": 5},
       "nothing": {"replies": None, "decision": None}, "answer-text": {"decision": "accept"},
       "author-number": {"author": 7, "replies": [{"author": 5, "text": 12, "ts": "2026-08-29T00:00:00Z", "sent_at": "2026-08-30T00:00:00Z"}], "decision": {"verdict": "comment", "by": 5, "text": 3}}}


@pytest.mark.parametrize("width", [1440], ids=["desk"])
@pytest.mark.parametrize("odd", ODD)
def test_an_oddly_stored_card_stops_no_page_after_it(visit, width, odd):
    path = visit.directory / "comments.json"
    store = json.loads(path.read_text())
    when = "2026-08-30T00:00:00Z"  # newest of the old ones: on the first page
    store["anchors"]["s:odd"] = [{"id": "odd", "anchor_id": "s:odd", "version": "v0", "author": "agent:old", "status": "addressed_by_agent", "text": "Oddly stored.",
                                  "created_at": when, "flagged_at": when, **ODD[odd]}]
    path.write_text(json.dumps(store))
    page, reads = visit()
    wrong = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    expect(page.locator('#sec-body-earlier [data-comment-id="odd"]')).to_have_count(1)
    _down(page, 5)
    page.wait_for_timeout(700)
    rows._polls(page, 1)
    assert not page.evaluate("() => !!AnnotateDocs.findComment('odd')")  # let go with its page, like any other
    page.evaluate("() => { document.querySelector('.earlier-top').scrollIntoView(); }")
    expect(page.locator('#sec-body-earlier [data-comment-id="odd"]')).to_have_count(1)
    page.evaluate("() => AnnotateDocs.reload()")
    page.wait_for_timeout(700)
    expect(page.locator('#sec-body-earlier [data-comment-id="odd"]')).to_have_count(1)
    assert not wrong and not _whole(reads), (wrong, _whole(reads))


def _walk(page):
    """Every card of Earlier feedback with the pages it stands on, read from the top to the end."""
    page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
    page.wait_for_timeout(600)
    stands = {}
    for _ in range(500):
        for i, cid in page.evaluate("() => [...document.querySelectorAll('#sec-body-earlier .earlier-block')].flatMap((b, i) => [...b.querySelectorAll('.citem')].map(e => [i, e.dataset.commentId]))"):
            stands.setdefault(cid, set()).add(i)
        at_end = page.evaluate("() => { const b = document.getElementById('drawer-body'), was = b.scrollTop; b.scrollTop += 700; return b.scrollTop === was; }")
        page.wait_for_timeout(80)
        if at_end and page.locator("#sec-body-earlier [role=status]").count() == 0:
            return stands
    raise AssertionError("the end was not reached")


@WIDTHS
def test_each_old_card_stands_once_whatever_becomes_old_or_open_meanwhile(visit, width):
    """Review 30: a page that was let go is read again after an agent settled, opened again and added cards on it."""
    page, reads = visit()
    path = visit.directory / "comments.json"

    def change(**cards):
        """Each card on v0 as its page of 50 has it by date: settled, or an open question."""
        store = json.loads(path.read_text())
        for cid, (when, settled) in cards.items():
            card = {"id": cid, "anchor_id": f"s:{cid}", "version": "v0", "author": "agent:old", "created_at": when, "replies": [], "text": "Asked long ago.",
                    "status": "addressed_by_agent" if settled else "open", "decision_request": {"prompt": f"{cid}?", "options": [{"id": "accept", "label": "Yes"}]}}
            store["anchors"][f"s:{cid}"] = [{**card, "decision": {"verdict": "accept", "ts": when}} if settled else card]
        path.write_text(json.dumps(store))
        rows._polls(page, 1)
        page.evaluate("() => AnnotateDocs.reload()")
        page.wait_for_timeout(600)
    second, fifth = "2026-08-15T03:30:00Z", "2026-08-08T03:30:00Z"
    change(second=(second, False), fifth=(fifth, False), again=(second, True))
    _down(page, 7)
    change(second=(second, True), fifth=(fifth, True), again=(second, False), top=("2026-08-30T00:00:00Z", True), last=("2026-07-01T00:00:00Z", True))
    old = {f"old-{n}" for n in range(N)}
    for more, gone in (({"second", "fifth", "top", "last"}, {"again"}), ({"second", "fifth", "top", "last", "again"}, set())):
        stands = _walk(page)
        assert not [cid for cid, pages in stands.items() if len(pages) != 1], stands
        assert (old | more) - set(stands) == set() and not gone & set(stands), (old | more) - set(stands)
        for cid in gone:  # an open question again: it needs the reviewer, also after its old page was read without it
            assert page.evaluate("id => !!AnnotateDocs.findComment(id)", cid)
            expect(page.locator(f'#comment-list [data-section="needs"] [data-comment-id="{cid}"]')).to_have_count(1)
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
        change(again=(second, True))
    assert not _whole(reads), _whole(reads)


@WIDTHS
def test_the_search_asks_the_server_and_keeps_its_words(visit, width):
    page, reads = visit()
    box = page.locator("#earlier-search")
    box.click()
    page.keyboard.type("hotel list", delay=30)
    found = [f"old-{n}" for n in range(N - 1, -1, -1) if n % 60 == 7]
    expect(page.locator(".earlier-say")).to_have_text(f"{len(found)} cards with “hotel list”, newest first")
    page.wait_for_function("n => document.querySelectorAll('#sec-body-earlier .citem').length === n", arg=len(found))
    assert page.evaluate(STATE)["drawn"] == found
    rows._polls(page, 1)
    page.evaluate("() => AnnotateDocs.reload()")  # the whole rail is drawn again
    page.wait_for_timeout(500)
    assert box.input_value() == "hotel list" and page.evaluate("() => document.activeElement.id") == "earlier-search"
    page.keyboard.type("s")
    expect(page.locator(".earlier-say")).to_have_text("No older card has “hotel lists”")
    box.fill("")
    expect(page.locator(".earlier-say")).to_have_text("Newest first")
    expect(page.locator(f'#comment-list [data-comment-id="old-{N - 1}"]')).to_be_visible()
    assert not _whole(reads), _whole(reads)


@WIDTHS
def test_words_typed_on_an_old_card_never_go_with_their_page(visit, width):
    page, reads = visit()
    _down(page, 3)
    page.wait_for_timeout(300)
    card = next(i for i in reversed(page.evaluate(STATE)["drawn"]) if int(i[4:]) % 2 == 0)
    page.locator(f'#comment-list [data-comment-id="{card}"] [data-action="open-card"]').click()
    box = page.locator(f'#comment-list [data-decision-say-ta="{card}"]')
    box.click()
    page.keyboard.type("Words of mine", delay=10)
    page.evaluate("() => document.activeElement.blur()")
    for y in (0, 99999, 0):
        page.evaluate("y => { document.getElementById('drawer-body').scrollTop = y; }", y)
        page.wait_for_timeout(400)
        expect(box).to_have_value("Words of mine")
    rows._polls(page, 2)
    page.evaluate("() => AnnotateDocs.reload()")
    expect(box).to_have_value("Words of mine")
    page.locator(EARLIER).click()  # closed: its cards are let go, not this one
    rows._polls(page, 1)
    expect(box).to_have_value("Words of mine")
    # Saved, it counts and goes once.
    page.locator(f'#comment-list [data-comment-id="{card}"] [data-note-action="add"]').click()
    expect(page.locator("#send-count")).to_have_text("1")
    rows._send(page, width, visit.sends, 1)
    expect(page.locator("#send-count")).to_have_text("0")
    store = json.loads((visit.directory / "comments.json").read_text())
    text = json.dumps(store)
    assert text.count("Words of mine") >= 1 and not _whole(reads), _whole(reads)


@WIDTHS
def test_an_older_version_reads_its_own_cards(visit, width):
    page, reads = visit(earlier=False)
    page.route("**/comments.json?view=old&list=version*", lambda route: route.abort(), times=1)
    page.evaluate("() => AA.go({ view: 'review', v: 'v0' })")
    expect(page.locator("#comment-list .is-stuck")).to_be_visible()
    rows._polls(page, 1)  # tried again
    page.wait_for_function("n => document.querySelectorAll('#comment-list .sec').length && AnnotateDocs.comments('review').filter(c => c.version === 'v0').length >= n / 2", arg=N)
    expect(page.locator("#comment-list .is-stuck")).to_have_count(0)
    page.evaluate("() => AA.go({ view: 'review', v: 'v1' })")
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v1", timeout=12000)  # v0 has no document here
    rows._polls(page, 2)
    assert page.evaluate("() => AnnotateDocs.comments('review').filter(c => c.id.startsWith('old-')).length") == 0  # let go
    assert not _whole(reads), _whole(reads)


@WIDTHS
def test_the_pencil_opens_the_box_where_it_was_pressed(visit, width):
    page, _reads = visit()
    page.locator('#comment-list [data-comment-id="old-418"] [data-action="open-card"]').click()
    box = page.locator('#sec-body-earlier [data-comment-id="old-418"] [data-decision-say-ta="old-418"]')
    expect(box).to_be_focused()
    page.wait_for_timeout(700)
    expect(box).to_be_in_viewport()
    expect(page.locator("#content-frame")).to_have_attribute("data-version", "v1")  # the document stays too


@WIDTHS
def test_a_read_that_fails_says_so_and_can_be_tried_again(visit, width):
    page, reads = visit(earlier=False)
    page.route("**/comments.json?view=old*", lambda route: route.abort())
    page.locator(EARLIER).click()
    again = page.locator("[data-old-again]")
    expect(again).to_be_visible()
    page.unroute("**/comments.json?view=old*")
    again.click()
    expect(page.locator(f'#comment-list [data-comment-id="old-{N - 1}"]')).to_be_visible()


@WIDTHS
def test_not_in_this_send_comes_by_fifty(visit, width):
    page, reads = visit(earlier=False)
    rows._add(page, "question-1", "Yes")  # something to send
    rows._open(page, width)
    page.locator("[data-sum-rest]").click()
    old = page.locator('#sum-list [data-sum-id^="old-"]')
    expect(old).to_have_count(50)
    count = page.locator("[data-sum-rest] .badge").inner_text()
    page.locator("[data-sum-more]").click()
    expect(old).to_have_count(100)
    ids = old.evaluate_all("rows => rows.map(r => Number(r.dataset.sumId.slice(4)))")
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == 100
    assert page.locator("[data-sum-rest] .badge").inner_text() == count
    page.evaluate("() => AA.send.close()")
    rows._polls(page, 2)
    assert page.evaluate(STATE)["held"] == 0 and not _whole(reads), _whole(reads)


def _all_of_rest(page, width):
    """The Send window with every older question of Not in this Send read: 210, more than one read may name (200)."""
    rows._open(page, width)
    if page.locator("[data-sum-rest]").get_attribute("aria-expanded") == "false":
        page.locator("[data-sum-rest]").click()
    for n in (50, 100, 150, 200):
        page.wait_for_function("n => document.querySelectorAll('#sum-list [data-sum-id^=\"old-\"]').length >= n && document.querySelector('[data-sum-more]')", arg=n)
        page.locator("[data-sum-more]").click()
    expect(page.locator('#sum-list [data-sum-id^="old-"]')).to_have_count(N // 2)


def _note(page, card, text):
    page.locator("#earlier-search").fill(f"Old question {card[4:]}?")
    expect(page.locator("#sec-body-earlier .citem")).to_have_count(4)  # 98, 198, 298 and 398
    rows._add(page, card, text)


LAST = "old-98"  # by name the last of the 210, so the first one a read of 200 names leaves out


@WIDTHS
def test_a_note_sent_elsewhere_leaves_the_window_past_200_held_questions(visit, width):
    """Review 30: the page kept its own old copy of a card no read named, and went on listing the note as not sent."""
    a, _ = visit()
    b, reads = visit(earlier=False)
    rows._add(b, "question-1", "Yes")
    _all_of_rest(b, width)
    _note(a, LAST, "A note from the other computer")
    rows._polls(b, 1)
    rows._shows(b, "2", "#sum-send-n")
    assert rows._window(b)[2] == ["question-1", LAST]
    rows._send(a, width, visit.sends, 1)
    rows._polls(b)
    rows._shows(b, "0", "#sum-send-n")
    number, _says, going, _words = rows._window(b)
    assert (number, going) == ("0", []) and rows._count(b) == "0"
    assert b.evaluate("id => AnnotateDocs.findComment(id).replies.every(r => r.sent_at !== null)", LAST)
    assert max(r.count("%2C") + r.count(",") for r in reads if "also=" in r) == 199 and not _whole(reads)


@WIDTHS
def test_a_note_sent_here_leaves_the_window_past_200_held_questions(visit, width):
    page, reads = visit(earlier=False)
    rows._add(page, "question-1", "Yes")
    _all_of_rest(page, width)
    page.locator(f'#sum-list [data-sum-edit="{LAST}"]').click()
    page.locator(f'#sum-list [data-decision-say-ta="{LAST}"]').click()
    page.keyboard.type("A note from here", delay=5)
    rows._shows(page, "2", "#sum-send-n")
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
    rows._polls(page, 3)
    rows._shows(page, "0")
    feedback(page)
    rows._add(page, "question-2", "Yes")  # with nothing to send the window does not open
    _all_of_rest(page, width)
    rows._polls(page, 3)
    number, _says, going, _words = rows._window(page)
    assert (number, going) == ("1", ["question-2"]) and rows._count(page) == "1"
    assert "A note from here" in (visit.directory / "comments.json").read_text() and not _whole(reads)


@WIDTHS
def test_a_note_sent_elsewhere_leaves_the_list_past_200_cards_with_typed_words(visit, width):
    """The cards he typed on are named first in each read; with 205 of them the sent one still gets its turn."""
    a, _ = visit()
    _note(a, LAST, "A note from the other computer")
    typed = [f"old-{n}" for n in range(N) if n not in (98, 99)][:205]
    b, reads = visit(earlier=False, keep={"annotate:drafts:/:review": json.dumps({f"say:{cid}": "Half a thought" for cid in typed})})
    rows._shows(b, rows._count(b))
    before = int(rows._count(b))
    assert b.evaluate("id => AnnotateDocs.findComment(id).replies.some(r => r.sent_at === null)", LAST)
    rows._send(a, width, visit.sends, 1)
    rows._polls(b, 3)
    assert b.evaluate("id => AnnotateDocs.findComment(id).replies.every(r => r.sent_at !== null)", LAST)
    assert int(rows._count(b)) == before - 1 and not _whole(reads)


@pytest.mark.parametrize("width", [1440], ids=["desk"])
def test_a_link_to_an_old_card_opens_past_200_cards_with_typed_words(visit, width):
    typed = [f"old-{n}" for n in range(N) if n not in (98, 99)][:205]
    page, reads = visit(earlier=False, keep={"annotate:drafts:/:review": json.dumps({f"say:{cid}": "Half a thought" for cid in typed})})
    page.evaluate("id => { location.hash = 'view=review&c=' + id; }", LAST)
    page.wait_for_function("id => !!AnnotateDocs.findComment(id)", arg=LAST)
    assert not _whole(reads)


@WIDTHS
def test_a_page_that_failed_to_load_says_so_and_comes_with_try_again(visit, width):
    page, reads = visit()
    page.route("**/comments.json?view=old*", lambda route: route.abort())
    asked = len(reads)
    page.evaluate("() => { const b = document.getElementById('drawer-body'); b.scrollTop = b.scrollHeight; }")
    again = page.locator("[data-old-again]")
    again.wait_for()
    page.evaluate("() => { const b = document.getElementById('drawer-body'); b.scrollTop -= 200; b.scrollTop += 200; }")
    page.wait_for_timeout(700)
    assert len(reads) == asked + 1 and page.evaluate(STATE)["pages"] == 1  # it is not asked for again by itself
    page.unroute("**/comments.json?view=old*")
    again.click()
    page.wait_for_function("() => document.querySelectorAll('.earlier-block').length >= 2")
    expect(again).to_have_count(0)


@pytest.fixture(scope="module", params=["v2.43.8", "8b465f82"], ids=["2.43.8", "2.43.9"])
def before_view_old(tmp_path_factory, request):
    """The code of the last two releases whose servers do not know view=old; the second one takes repeated saves."""
    root = tmp_path_factory.mktemp("before")
    got = subprocess.run(["git", "archive", "-o", str(root / "src.tar"), request.param, "src"], cwd=Path(__file__).parents[2], capture_output=True)
    if got.returncode:
        pytest.skip(f"{request.param} is not in this clone")
    subprocess.run(["tar", "-xf", str(root / "src.tar"), "-C", str(root)], check=True)
    return str(root / "src")


@pytest.mark.parametrize("at", ["earlier", "search", "version", "rest"])
def test_after_a_roll_back_the_open_page_asks_to_be_reloaded(tmp_path, monkeypatch, before_view_old, at):
    directory = _directory(tmp_path)
    _long_history(directory, 120)
    with _session(tmp_path, directory) as (page, base, restart):
        rail = page.locator("#comment-list")
        page.locator('#comment-list [data-reply-for="reply-card"]').fill("Typed before the reload")
        if at == "search":
            page.locator(EARLIER).click()
            page.locator("#sec-body-earlier .citem").first.wait_for()
        errors, bodies = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: "view=old" in r.url and bodies.append(r.url))
        monkeypatch.setenv("PYTHONPATH", before_view_old)
        restart()
        whole = page.request.get(base + "comments.json?view=old&list=earlier&doc=review").json()
        assert "ids" not in whole and whole["anchors"]  # it is the older server: the whole list, no page of 50
        where = rail
        if at == "earlier":
            page.locator(EARLIER).click()
        elif at == "search":
            page.locator("#earlier-search").fill("question")
        elif at == "version":
            page.evaluate("() => AA.go({ view: 'review', v: 'v0' })")
        else:
            page.evaluate("() => AA.send.open()")
            page.locator("[data-sum-rest]").first.click()
            where = page.locator("#sum-list")
        button = where.locator("[data-reload-page]")
        button.wait_for(timeout=20000)
        assert "Reload it to see" in where.inner_text()
        for _ in range(3):
            page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_timeout(400)
        assert not errors and len(bodies) == 1, (errors, bodies)  # it is asked once per tab
        assert button.is_visible()
        button.click()
        page.wait_for_function("() => !document.querySelector('[data-reload-page]') && document.querySelector('#comment-list [data-reply-for=\"reply-card\"]')")
        expect(page.locator('#comment-list [data-reply-for="reply-card"]')).to_have_value("Typed before the reload")
