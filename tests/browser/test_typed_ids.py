"""A typed text has an id: a box empties only when the server has that very text, never one with the same words."""
import json
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import Hold, _open_send, _poll, _press_send, _store
from test_typed_text_kept import GENERAL, WIDTHS, _count, _old_page, _two

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
# The last release without ids; its tag, or here the commit it was made from.
BEFORE = ("v2.43.7", "8e2b273f")
OLD_FILES = ("shell.js", "typed.js", "app.js", "library.js")  # a tab of that release has all its files from it


def _file_before(name, releases=BEFORE):
    for release in releases:
        out = subprocess.run(["git", "show", f"{release}:src/agent_annotate/web/{name}"], capture_output=True, cwd=Path(__file__).parent)
        if out.returncode == 0:
            return out.stdout.decode()
    pytest.skip("the release before ids is not in this checkout")


@contextmanager
def _plan(tmp_path, monkeypatch, width):
    """(first tab, show(tab, version) with its general feedback open, sent() → the versions GENERAL went out from)."""
    directory = _old_page(tmp_path)
    for n in (1, 2, 3):
        publish_plan_revision(directory, "alpha", f"<h1>Alpha {n}</h1><p>Plan.</p>", title="Alpha")
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"] * 4, directory=directory) as (page, directory, _, sends):
        page.set_viewport_size({"width": width, "height": 960})

        def show(tab, version):
            tab.evaluate("v => window.AA.go({ view: 'plans', plan: 'alpha', v })", version)
            tab.wait_for_function("v => window.AnnotateDocs.viewDoc() === 'plans' && window.AnnotateDocs.version('plans') === v", arg=version)
            ready(tab)
            feedback(tab)
            if not tab.locator("#gf-ta").is_visible():
                tab.locator("#general-feedback-toggle").click()

        def send(tab, n):
            assert _press_send(tab, width) is None
            wait_sends(sends, n)

        yield page, show, send, lambda: sorted(c["version"] for c in _store(directory) if c["text"] == GENERAL)


def _hears(tab):
    for _ in range(2):
        tab.wait_for_timeout(1000)
        _poll(tab)


LINE = "() => document.getElementById('gf-ta-say').textContent"


def _saved(tab):
    """How many texts with these words this device knows as saved."""
    return tab.evaluate("""text => Object.keys(localStorage).filter(k => k.startsWith('annotate:typed:') && !k.endsWith('~') && JSON.parse(localStorage[k]).text === text
        && (JSON.parse(localStorage[k + '~'] || '{}')).saved).length""", GENERAL)


def _goes(tab, text):
    """How many cards on the server have these words."""
    return tab.evaluate("""async text => Object.values((await (await fetch('./comments.json?view=poll')).json()).anchors).flat()
        .filter(c => c.text === text).length""", text)


def _both_send(first, other, width):
    """Both have the Send window open and press; the second has heard nothing of the first by then."""
    _open_send(other, width)
    reads = [Hold(other, "**/comments.json*"), Hold(other, "**/api/poll*")]
    first()
    with other.expect_request(lambda r: r.method == "POST" and "/api/comments?" in r.url):  # its own save goes out too
        other.locator("#round-submit-btn").click(timeout=3000)
    for read in reads:
        read.release()
    other.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))", timeout=40000)
    other.wait_for_function("() => !document.getElementById('round-submit-btn').textContent.includes('Sending')", timeout=40000)
    other.keyboard.press("Escape")


def _forgets(tab):
    """No tab has noted which text the plan's stored draft is, as in a release before that."""
    tab.evaluate("() => [localStorage, sessionStorage].forEach(s => Object.keys(s).filter(k => k.startsWith('annotate:typed-box:')).forEach(k => s.removeItem(k)))")


def _keeps(tab, text):
    _hears(tab)
    assert tab.locator("#gf-ta").input_value() == text and _count(tab) == "1"


@WIDTHS
@pytest.mark.parametrize("odd", [[None], ["x"], "x", 5], ids=["null", "text in it", "text", "number"])
def test_an_oddly_stored_list_of_ids_stops_nothing(tmp_path, monkeypatch, width, odd):
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        show(page, "v3")
        page.locator("#gf-ta").fill(GENERAL)
        send(page, 1)
        path = next(tmp_path.rglob("comments.json"))
        store = json.loads(path.read_text())
        card = next(c for items in store["anchors"].values() for c in items if c["text"] == GENERAL)
        card["typed"] = [*odd, *card["typed"]] if isinstance(odd, list) else odd
        path.write_text(json.dumps(store))
        wrong = []
        page.on("pageerror", lambda e: wrong.append(str(e)))
        page.reload(wait_until="networkidle")
        show(page, "v2")
        assert page.evaluate("id => 'typed' in AnnotateDocs.typed.store().anchors[id][0]", card["anchor_id"])  # the page has read it
        page.locator("#gf-ta").fill("Other words.")
        _keeps(page, "Other words.")
        send(page, 2)
        assert not wrong and sent() == ["v3"] and _goes(page, "Other words.") == 1


@WIDTHS
@pytest.mark.parametrize("first", ["old-release", "goes-on-to-v3", "reloads"])
def test_the_same_words_typed_on_two_versions_are_two_texts(tmp_path, monkeypatch, width, first):
    """Review 24. The first tab sends its own; the second keeps its words, and they can still go."""
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        other = _two(page, width)
        show(other, "v2")
        if first == "old-release":
            for name in OLD_FILES:
                page.route(f"**/{name}*", lambda route, _request, body=_file_before(name): route.fulfill(body=body, content_type="text/javascript"))
            page.reload(wait_until="networkidle")
        show(page, "v1")
        for tab in (page, other):
            assert tab.locator("#gf-ta").input_value() == ""
            tab.locator("#gf-ta").fill(GENERAL)
        if first == "old-release":
            for name in OLD_FILES:
                page.unroute(f"**/{name}*")
        if first != "goes-on-to-v3":
            page.reload(wait_until="networkidle")
        sent_on = "v3" if first == "goes-on-to-v3" else "v1"
        show(page, sent_on)
        assert page.locator("#gf-ta").input_value() == GENERAL
        send(page, 1)
        _keeps(other, GENERAL)
        assert sent() == [sent_on]
        if first != "old-release":  # there nothing tells which of the two went, so neither counts as saved
            assert _saved(other) == 1 and other.evaluate(LINE).startswith("The same words were sent at ")
        other.reload(wait_until="networkidle")
        show(other, "v2")
        _keeps(other, GENERAL)
        send(other, 2)  # also while the line stands there: he pressed it
        assert sent() == sorted([sent_on, "v2"])


@WIDTHS
@pytest.mark.parametrize("second", ["same-version", "newer-version", "slept"])
def test_one_text_shown_in_two_tabs_goes_once(tmp_path, monkeypatch, width, second):
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        if second == "slept":  # it hears nothing of what the first tab does
            page.context.add_init_script("window.addEventListener('storage', e => e.stopImmediatePropagation(), true)")
        other = _two(page, width)
        show(other, "v1" if second == "same-version" else "v3")
        assert other.locator("#gf-ta").input_value() == GENERAL
        send(page, 1)
        _hears(other)
        assert sent() == ["v1"]
        # The cursor is in the box: nothing is taken from under his hands. It empties when he leaves it.
        assert other.evaluate("document.activeElement.id") == "gf-ta" and other.locator("#gf-ta").input_value() == GENERAL
        other.locator("#gf-ta").blur()
        playwright.expect(other.locator("#gf-ta")).to_have_value("")
        playwright.expect(other.locator("#send-count")).to_have_text(re.compile("^0?$"))
        other.reload(wait_until="networkidle")
        show(other, "v1")
        assert other.locator("#gf-ta").input_value() == ""


@WIDTHS
def test_words_that_went_without_an_id_stay_with_a_line(tmp_path, monkeypatch, width):
    """As a tab of an older release sends them, or an older server stores them. The line goes when the words change."""
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        other = _two(page, width)
        show(other, "v1")
        box = other.locator("#gf-ta")
        hint, place = other.evaluate(LINE), box.bounding_box()
        page.route("**/api/comments?*", lambda route: route.continue_(post_data=json.dumps({k: v for k, v in route.request.post_data_json.items() if k != "typed"})))
        send(page, 1)
        box.blur()
        _keeps(other, GENERAL)
        assert other.evaluate(LINE).startswith("The same words were sent at ") and box.bounding_box() == place
        box.press("End")
        box.press("!")
        other.wait_for_function("hint => document.getElementById('gf-ta-say').textContent === hint", arg=hint)
        assert box.bounding_box() == place
        box.press("Backspace")  # typed since: the same words again are his
        other.wait_for_timeout(500)
        assert other.evaluate(LINE) == hint
        send(other, 2)
        assert sent() == ["v1", "v1"]


@WIDTHS
@pytest.mark.parametrize("known", [True, False], ids=["known", "draft-of-an-older-release"])
def test_cancel_on_one_version_keeps_the_same_words_of_another(tmp_path, monkeypatch, width, known):
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        other = _two(page, width)
        show(other, "v2")
        show(page, "v1")
        for tab in (page, other):
            tab.locator("#gf-ta").fill(GENERAL)
        if not known:  # which of the two this box has: then neither counts as cancelled
            _forgets(page)
            page.reload(wait_until="networkidle")
            show(page, "v1")
        page.locator("#gf-cancel").click()
        assert page.evaluate("() => Object.keys(localStorage).filter(k => /^annotate:typed:.*~$/.test(k) && JSON.parse(localStorage[k]).cut).length") == int(known)
        _keeps(other, GENERAL)
        other.reload(wait_until="networkidle")
        show(other, "v2")
        _keeps(other, GENERAL)
        send(other, 1)
        assert sent() == ["v2"]


@WIDTHS
def test_a_save_carries_the_id_of_its_text(tmp_path, monkeypatch, width):
    """A second try has the same id, also after a reload and from another tab; a text typed on or typed anew has its own."""
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        def fails(tab):
            """What a save the server refuses carries, beside the save's own id."""
            carried = []
            tab.route("**/api/comments*", lambda route: (carried.append([t for t in route.request.post_data_json["typed"] if t["mark"] != "save"]), route.fulfill(status=409, content_type="application/json", body='{"error":"refused"}')), times=1)
            assert _press_send(tab, width)
            tab.keyboard.press("Escape")
            feedback(tab)  # on the phone the box is in the sheet, which the Send window closed
            (typed,), = carried
            return typed

        show(page, "v1")
        page.locator("#gf-ta").press_sequentially(GENERAL)
        first = fails(page)
        assert first["mark"].startswith(f"{len(GENERAL)}:")
        other = _two(page, width)
        show(other, "v1")
        page.reload(wait_until="networkidle")
        show(page, "v1")
        assert fails(page) == fails(other) == first
        page.locator("#gf-ta").press("End")
        page.locator("#gf-ta").press_sequentially("!")
        second = fails(page)
        page.locator("#gf-ta").press("Backspace")
        third = fails(page)
        assert len({typed["id"] for typed in (first, second, third)}) == 3 and third["mark"] == first["mark"]
        send(page, 1)
        assert sent() == ["v1"]


@WIDTHS
def test_one_text_typed_on_in_two_tabs_at_once_becomes_two(tmp_path, monkeypatch, width):
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, _sent):
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        other = _two(page, width)
        show(other, "v1")
        for tab, more in ((page, ", here"), (other, ", there")):
            tab.locator("#gf-ta").evaluate("(ta, text) => { ta.value += text; ta.dispatchEvent(new InputEvent('input', { bubbles: true })); }", more)
        send(page, 1)
        _keeps(other, GENERAL + ", there")


@WIDTHS
@pytest.mark.parametrize("again", [False, True], ids=["", "reloaded"])
@pytest.mark.parametrize("picked", ["older", "newer"])
def test_put_it_back_takes_the_text_that_was_picked(tmp_path, monkeypatch, width, picked, again):
    """Review 31. Two texts with the same words; the box empties when the picked one goes, never when the other does."""
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        at = "v1" if picked == "newer" else "v2"  # where the other one goes out from: this tab's list has it then
        box = _two(page, width)  # it had only the older one
        show(box, at)
        assert box.locator("#gf-ta").input_value() == GENERAL
        page.evaluate("() => localStorage.removeItem('annotate:drafts:/:plan:alpha')")
        other = _two(page, width)
        show(other, "v2")
        assert other.locator("#gf-ta").input_value() == ""
        other.locator("#gf-ta").fill(GENERAL)
        page.locator("#gf-ta").press("End")  # typed on in the older one: neither is a later state of the other
        page.locator("#gf-ta").press("!")
        page.locator("#gf-ta").press("Backspace")
        page.evaluate("() => localStorage.removeItem('annotate:drafts:/:plan:alpha')")
        box.reload(wait_until="networkidle")
        show(box, at)
        assert box.locator("#gf-ta").input_value() == ""
        box.locator("#typed-here > .gf-row").click()
        rows = box.locator("#typed-here .typed-item")  # the one typed in last first: the older
        playwright.expect(rows).to_have_count(2)
        rows.nth(1 if picked == "newer" else 0).get_by_role("button", name="Put it back").click()
        if again:
            box.reload(wait_until="networkidle")
            show(box, at)
        box.locator("#gf-ta").blur()
        not_picked, its = (page, other) if picked == "newer" else (other, page)
        send(not_picked, 1)
        _keeps(box, GENERAL)
        send(its, 2)
        _hears(box)
        assert box.locator("#gf-ta").input_value() == "" and sent() == ["v1", "v2"]


@WIDTHS
@pytest.mark.parametrize("note", ["none", "of other words"])
@pytest.mark.parametrize("second", ["sends at once", "waits"])
def test_a_draft_of_an_older_release_goes_once(tmp_path, monkeypatch, width, second, note):
    """Review 31. Two tabs open one draft that has no note, or the note of what stood there before a tab of the older release
    typed on: it is the only open text with these words, so the second Send brings no second card."""
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        _forgets(page)
        if note != "none":
            page.evaluate("() => localStorage.setItem('annotate:typed-box:/:gf|plan:alpha|', JSON.stringify({ id: 'before', mark: '3:abc' }))")
        page.context.add_init_script("window.addEventListener('storage', e => e.stopImmediatePropagation(), true)")  # neither hears of the other
        other = _two(page, width)
        page.reload(wait_until="networkidle")
        for tab in (page, other):
            show(tab, "v1")
            assert tab.locator("#gf-ta").input_value() == GENERAL
        if second == "sends at once":
            _both_send(lambda: send(page, 1), other, width)
        else:
            send(page, 1)
            other.locator("#gf-ta").blur()
        _hears(other)
        assert sent() == ["v1"] and other.locator("#gf-ta").input_value() == ""


@WIDTHS
@pytest.mark.parametrize("words", ["sent before", "joined"])
def test_a_draft_that_is_no_known_text_goes_once_from_two_tabs(tmp_path, monkeypatch, width, words):
    """Its words were sent before, or it was joined from two texts: it stays, it goes from the first tab that sends it, and
    from no other. A later draft with the same words goes again."""
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        text = GENERAL if words == "sent before" else GENERAL + "\n\n" + GENERAL
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        send(page, 1)
        page.context.add_init_script("window.addEventListener('storage', e => e.stopImmediatePropagation(), true)")
        other, n = _two(page, width), 1
        for _ in range(2):
            page.evaluate("text => localStorage.setItem('annotate:drafts:/:plan:alpha', JSON.stringify({ gf: text }))", text)
            for tab in (page, other):
                tab.reload(wait_until="networkidle")
                show(tab, "v1")
                tab.locator("#gf-ta").blur()
                _keeps(tab, text)
            if words == "sent before":
                assert page.evaluate(LINE).startswith("The same words were sent at ")
            n += 1
            _both_send(lambda: send(page, n), other, width)
            _hears(other)
            assert other.locator("#gf-ta").input_value() == ""
            assert _goes(page, text) == (n if words == "sent before" else n - 1), n


@WIDTHS
def test_a_text_typed_anew_in_a_tab_of_an_older_release_goes_once(tmp_path, monkeypatch, width):
    """Review 31: that tab sends the text a new one had noted, and leaves the note as it is. The same words typed there again
    are another text, and the only open one: a tab opened then has that one in its box, not a third."""
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        old = _two(page, width)
        for name in OLD_FILES:  # 2.43.9 sends ids and notes none beside the box, like 2.43.10
            old.route(f"**/{name}*", lambda route, _request, body=_file_before(name, ("v2.43.9",)): route.fulfill(body=body, content_type="text/javascript"))
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        page.goto("about:blank")
        old.reload(wait_until="networkidle")
        show(old, "v1")
        assert old.locator("#gf-ta").input_value() == GENERAL
        send(old, 1)
        assert old.locator("#gf-ta").input_value() == ""
        old.locator("#gf-ta").fill(GENERAL)
        fresh = _two(old, width)
        show(fresh, "v1")
        assert fresh.locator("#gf-ta").input_value() == GENERAL
        fresh.locator("#gf-ta").blur()
        _both_send(lambda: send(old, 2), fresh, width)
        _hears(fresh)
        assert sent() == ["v1", "v1"] and fresh.locator("#gf-ta").input_value() == ""


@WIDTHS
@pytest.mark.parametrize("ends", ["saved", "refused"])
def test_a_reload_during_the_save_of_the_same_words_keeps_the_box(tmp_path, monkeypatch, width, ends):
    with _plan(tmp_path, monkeypatch, width) as (page, show, _send, sent):
        other = _two(page, width)
        show(other, "v2")
        show(page, "v1")
        for tab in (page, other):
            tab.locator("#gf-ta").fill(GENERAL)
        held, waits = [], [True]

        def answer(route):
            if waits[0]:
                held.append(route)
            elif ends == "saved":
                route.continue_()
            else:
                route.fulfill(status=409, content_type="application/json", body='{"error":"refused"}')

        page.context.route("**/api/comments?*", answer)
        _open_send(page, width)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))")
        other.reload(wait_until="load")  # a save is on its way, so the network does not rest
        ready(other)
        show(other, "v2")
        assert other.locator("#gf-ta").input_value() == GENERAL
        waits[0] = False
        for route in held:
            answer(route)
        page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))")
        _hears(other)
        assert other.locator("#gf-ta").input_value() == GENERAL  # not empty, and not twice
        if ends == "saved":
            assert sent() == ["v1"]
        else:
            assert page.locator("#gf-ta").input_value() == GENERAL
