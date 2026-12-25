"""#40118: text typed on cards the short list leaves out is always in view, the Send number never jumps,
and the Send summary lists what goes, also answers saved in another tab."""

import json

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import _open_send, _page, _poll, _press_send, _publish, _rounds, _store

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
OLD = [f"old-{n}" for n in range(1, 6)]
TEXTS = [f"Typed on old card {n}" for n in range(1, 6)]
GENERAL = "Typed general feedback"
# What typing these texts leaves on the device: the drafts, and a record of each (typed.js).
PLANT = """drafts => { localStorage.setItem('annotate:drafts:/:review', JSON.stringify(drafts));
  const now = Date.now(); Object.entries(drafts).forEach(([k, text], i) => localStorage.setItem('annotate:typed:/:planted-' + i, JSON.stringify(
    { id: 'planted-' + i, kind: k === 'gf' ? 'gf' : 'say', card: k === 'gf' ? undefined : k.slice(4), doc: 'review', label: 'Answer or note', text, start: now, at: now, tab: 'before' }))); }"""
# Every Send number and rail text the page showed, sampled from the first script on.
WATCH = """if (top === window) { window.__seen = []; setInterval(() => {
  const n = document.getElementById('send-count'), list = document.getElementById('comment-list');
  if (!window.AA || document.body.dataset.ready !== '1' || !n) return;
  const row = JSON.stringify([n.textContent, /^Loading feedback/.test(list.innerText.trim()) && list.children.length === 1]);
  if (__seen[__seen.length - 1] !== row) __seen.push(row); }, 25); }"""


def _old_page(tmp_path):
    """The page with five settled questions of v1 that no later version asks, so the short list leaves them out."""
    directory = _page(tmp_path)
    store = json.loads((directory / "comments.json").read_text())
    for n, cid in enumerate(OLD, 1):
        store["anchors"][f"d:{cid}"] = [dict(store["anchors"][f"d:q{n}"][0], id=cid, anchor_id=f"d:{cid}", number=100 + n, status="addressed_by_agent",
                                             decision_request={"prompt": f"Old question {n}?", "options": []}, response_text="Done.")]
    (directory / "comments.json").write_text(json.dumps(store))
    return directory


def _open(tmp_path, page, directory, width, drafts):
    """v2 has asked every open question again; `drafts` were typed on older cards; the page opens on v2."""
    page.set_viewport_size({"width": width, "height": 960})
    page.set_default_timeout(15000)
    _publish(tmp_path, directory, page.url.split("#")[0], "v2")
    page.evaluate(PLANT, drafts)
    page.context.add_init_script(WATCH)
    _reload(page)


def _reload(page):
    page.reload(wait_until="networkidle")
    ready(page)
    feedback(page)
    page.wait_for_timeout(300)


def _five():
    return {**{"say:" + cid: text for cid, text in zip(OLD, TEXTS, strict=True)}, "gf": GENERAL}


def _rail(page):
    return page.evaluate("""() => { const l = document.getElementById('comment-list');
        return l.innerText + ' ' + [...l.querySelectorAll('textarea')].map(t => t.value).join(' '); }""")


def _seen(page):
    return [tuple(json.loads(row)) for row in page.evaluate("() => window.__seen")]


def _count(page):
    return page.locator("#send-count").text_content()


def _went(directory):
    return sorted(a["text"] for r in _rounds(directory) for a in r["answers"])


@WIDTHS
def test_typed_text_on_old_cards_shows_counts_and_goes_without_the_whole_list(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        whole = []
        page.route("**/comments.json?view=poll*", lambda route: (whole.append(1), route.abort())[1])
        _open(tmp_path, page, directory, width, _five())
        page.wait_for_function("() => document.getElementById('send-count').textContent === '6'")
        rail = _rail(page)
        assert all(text in rail for text in TEXTS) and "Kept on this device" not in rail
        assert page.locator('#comment-list [data-section="needs"]').count() == 1  # the open questions are there too
        assert {n for n, _ in _seen(page)} <= {"…", "6"} and not any(blank for _, blank in _seen(page)), _seen(page)
        _open_send(page, width)
        page.wait_for_timeout(300)
        window = page.locator("#sum-list").inner_text()
        assert all(text in window for text in TEXTS) and page.locator("#sum-send-n").text_content() == "6"
        page.keyboard.press("Escape")
        assert _press_send(page, width) is None
        wait_sends(sends, 1)
        assert _went(directory) == sorted([*TEXTS, GENERAL])
        page.wait_for_timeout(500)
        playwright.expect(page.locator("#send-count")).to_have_text("0", timeout=5000)
        assert _count(page) == "0" and not whole


@WIDTHS
def test_while_the_cards_cannot_be_read_the_text_stays_in_view_and_no_number_shows(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        failing = [True]
        page.route("**/comments.json?*also=*", lambda route: route.abort() if failing[0] else route.continue_())
        _open(tmp_path, page, directory, width, _five())
        page.wait_for_timeout(1500)
        rail = _rail(page)
        assert all(text in rail for text in TEXTS) and rail.count("Kept on this device, not sent") == 5
        assert page.locator('#comment-list [data-section="needs"]').count() == 1
        assert _count(page) == "…"
        assert "Older cards are not loaded. What you typed is kept on this device." in rail
        said = page.locator("#round-bar" if width == 390 else ".hdr").inner_text()
        assert "Older cards not loaded" in said, said
        _open_send(page, width)
        page.wait_for_timeout(300)
        window = page.locator("#sum-list").inner_text()
        assert "Not in this Send" in window and all(text in window for text in TEXTS)
        page.keyboard.press("Escape")
        failing[0] = False
        _poll(page)
        page.wait_for_function("() => document.getElementById('send-count').textContent === '6'")
        feedback(page)
        assert "Kept on this device" not in _rail(page)
        assert [n for n, _ in _seen(page)] == ["…", "6"] and not any(blank for _, blank in _seen(page)), _seen(page)


@WIDTHS
def test_a_send_says_what_stayed_behind_and_why(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        page.route("**/comments.json?*also=*", lambda route: route.abort())
        _open(tmp_path, page, directory, width, _five())
        page.wait_for_timeout(500)
        _open_send(page, width)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => /kept on this device/.test(document.getElementById('round-confirm-sub').textContent)", timeout=30000)
        assert "5 kept on this device, not sent: their cards are not loaded yet." in page.locator("#round-confirm-sub").text_content()
        assert all(text in page.locator("#sum-list").inner_text() for text in TEXTS)
        assert _went(directory) == [GENERAL]
        stored = page.evaluate("() => Object.values(JSON.parse(localStorage.getItem('annotate:drafts:/:review')))")
        assert sorted(stored) == TEXTS


@pytest.mark.parametrize("in_time", [True, False], ids=["in time", "too late"])
def test_a_card_that_arrives_during_the_send_is_sent_or_named(tmp_path, monkeypatch, in_time):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, _sends):
        mode, reads, rounds = ["fail"], [], []

        def read(route):
            if mode[0] == "hold":
                reads.append(route)
            elif mode[0] == "fail":
                route.abort()
            else:
                route.continue_()

        page.route("**/comments.json?*also=*", read)
        _open(tmp_path, page, directory, 1440, {"say:old-1": TEXTS[0]})
        page.locator("#comment-list [data-decision-say-ta]").first.fill("An answer that is there")
        _open_send(page, 1440)
        page.wait_for_timeout(2300)  # the summary's own read no longer counts
        if in_time:
            mode[0] = "go"
            gone = []  # no read succeeds after the Send: the page itself knows what went
            page.on("request", lambda r: gone.append(1) if "/api/rounds/submit" in r.url else None)
            page.route("**/comments.json*", lambda route: route.abort() if gone else route.fallback())
            assert _press_send_open(page) is None
            assert _went(directory) == ["An answer that is there", TEXTS[0]]  # each once
            assert _count(page) == "0"
            return
        mode[0] = "hold"
        page.route("**/api/rounds/submit*", lambda route: rounds.append(route))
        page.locator("#round-submit-btn").click()
        for _ in range(200):
            if rounds:
                break
            page.wait_for_timeout(50)
        mode[0] = "go"
        reads[0].continue_()
        page.wait_for_function("() => window.AnnotateDocs.comments(true).some(c => c.id === 'old-1')")
        rounds[0].continue_()
        playwright.expect(page.locator("#round-confirm-sub")).to_contain_text("1 kept on this device, not sent: its card loaded while this was being sent")
        assert TEXTS[0] in _rail(page) and not any(TEXTS[0] in t for t in _went(directory))


def _press_send_open(page):
    page.locator("#round-submit-btn").click()
    page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis') || /kept|Failed|Not confirmed/.test(document.getElementById('round-confirm-sub').textContent)")
    return page.locator("#round-confirm-sub").text_content() if page.locator("#round-confirm-backdrop.vis").count() else None


def test_texts_past_the_two_hundredth_card_are_named_as_kept(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, _sends):
        many = {f"say:gone-{n:03}": f"Text {n}" for n in range(200)}  # sorted before old-1
        _open(tmp_path, page, directory, 1440, {**many, "say:old-1": TEXTS[0]})
        row = page.locator("#comment-list", has_text=TEXTS[0])
        playwright.expect(row).to_contain_text("More than 200 older cards have text")
        assert "Loading its card" not in _rail(page)
        page.locator("#comment-list [data-decision-say-ta]").first.fill("An answer that is there")
        _open_send(page, 1440)
        said = _press_send_open(page)
        assert "1 kept on this device, not sent: more than 200 older cards have text" in said


def _two(page, width):
    with page.expect_popup() as popup:
        page.evaluate("() => { window.open(location.href); }")
    other = popup.value
    other.set_viewport_size({"width": width, "height": 960})
    other.set_default_timeout(15000)
    other.wait_for_load_state("networkidle")
    ready(other)
    feedback(other)
    return other


def _box(tab, cid):
    return tab.locator(f'#comment-list [data-decision-say-ta="{cid}"]').first


def test_feedback_sent_for_the_review_never_empties_a_plans_box(tmp_path, monkeypatch):
    directory = _old_page(tmp_path)
    publish_plan_revision(directory, "alpha", "<h1>Alpha</h1><p>First plan.</p>", title="Alpha")
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, directory, _, _sends):
        _open(tmp_path, page, directory, 1440, {"gf": GENERAL})
        other = _two(page, 1440)
        other.evaluate("() => window.AA.go({ view: 'plans', plan: 'alpha' })")
        playwright.expect(other.frame_locator("#content-frame").locator("h1")).to_have_text("Alpha")
        ready(other)
        feedback(other)
        if not other.locator("#gf-ta").is_visible():
            other.locator("#general-feedback-toggle").click()
        other.locator("#gf-ta").fill(GENERAL)
        assert _press_send(page, 1440) is None
        other.wait_for_timeout(600)
        _poll(other)
        other.wait_for_timeout(1000)
        assert other.evaluate("() => (JSON.parse(localStorage.getItem('annotate:drafts:/:review') || '{}')).gf") is None
        assert other.locator("#gf-ta").input_value() == GENERAL


@WIDTHS
@pytest.mark.parametrize("sent_on", ["v1", "v3"])
def test_a_plans_box_keeps_its_words_when_the_same_words_go_from_another_version(tmp_path, monkeypatch, sent_on, width):
    """The same feedback typed on v1 and on v2. One tab sends it: on v1, where an earlier release kept the words, or on v3,
    where they went along. The server has nothing for v2, so that box keeps them and they can still go."""
    directory = _old_page(tmp_path)
    for n in (1, 2, 3):
        publish_plan_revision(directory, "alpha", f"<h1>Alpha {n}</h1><p>Plan.</p>", title="Alpha")
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"] * 2, directory=directory) as (page, directory, _, sends):
        page.set_viewport_size({"width": width, "height": 960})

        def show(tab, version):
            tab.evaluate("v => window.AA.go({ view: 'plans', plan: 'alpha', v })", version)
            tab.wait_for_function("v => window.AnnotateDocs.viewDoc() === 'plans' && window.AnnotateDocs.version('plans') === v", arg=version)
            ready(tab)
            feedback(tab)
            if not tab.locator("#gf-ta").is_visible():
                tab.locator("#general-feedback-toggle").click()

        def sent():
            return sorted(c["version"] for c in _store(directory) if c["text"] == GENERAL)

        other = _two(page, width)
        show(page, "v1")
        show(other, "v2")
        for tab in (page, other):
            assert tab.locator("#gf-ta").input_value() == ""
            tab.locator("#gf-ta").fill(GENERAL)
        if sent_on == "v1":  # a record as 2.43.5 leaves it says no version; the tab then loads this release
            page.evaluate("""text => { const PAGE = 'annotate:typed:/:'; let n = 0;
                for (const k of Object.keys(localStorage)) if (k.startsWith(PAGE) && !k.endsWith('~')) {
                  const r = JSON.parse(localStorage.getItem(k)); if (r.text !== text) continue;
                  n++; delete r.v; localStorage.setItem(k, JSON.stringify(r)); }
                if (n !== 2) throw new Error('records: ' + n); }""", GENERAL)
            page.reload(wait_until="networkidle")
        show(page, sent_on)
        assert page.locator("#gf-ta").input_value() == GENERAL
        assert _press_send(page, width) is None
        wait_sends(sends, 1)
        for _ in range(2):
            other.wait_for_timeout(1000)
            _poll(other)
        assert sent() == [sent_on]
        assert other.locator("#gf-ta").input_value() == GENERAL and _count(other) == "1"
        assert _press_send(other, width) is None
        wait_sends(sends, 2)
        assert sent() == sorted([sent_on, "v2"])


def test_the_other_tab_keeps_a_text_until_the_server_has_it(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, _sends):
        _open(tmp_path, page, directory, 1440, _five())
        other = _two(page, 1440)
        # Cleared in the first tab without the server having it (deleted by hand): the second tab still holds it.
        _box(page, "old-1").fill("")
        other.wait_for_timeout(600)
        _poll(other)
        assert _box(other, "old-1").input_value() == TEXTS[0]
        # The save of the second text is refused: it stays in both tabs.
        page.route("**/api/comments/old-2/**", lambda route: route.fulfill(status=409, content_type="application/json", body='{"error":"refused"}'))
        assert "Failed" in (_press_send(page, 1440) or "")
        other.wait_for_timeout(600)
        _poll(other)
        assert _box(other, "old-2").input_value() == TEXTS[1] and _box(page, "old-2").input_value() == TEXTS[1]
        # The ones the server has are no longer offered in the second tab.
        assert not any(TEXTS[n] in "".join(_values(other)) for n in (2, 3, 4))


def test_a_text_changed_in_the_other_tab_after_the_send_started_stays(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, _sends):
        _open(tmp_path, page, directory, 1440, {"say:old-1": TEXTS[0], "say:old-2": TEXTS[1]})
        other = _two(page, 1440)
        held = []
        page.route("**/api/comments/old-1/**", lambda route: held.append(route))
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        _box(other, "old-1").fill(TEXTS[0] + ", and more")
        held[0].continue_()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis') || /Not sent|kept/.test(document.getElementById('round-confirm-sub').textContent)")
        other.wait_for_timeout(600)
        _poll(other)
        assert _went(directory) == TEXTS[:2]
        assert _box(other, "old-1").input_value() == TEXTS[0] + ", and more"
        playwright.expect(other.locator("#send-count")).to_have_text("1", timeout=5000)
        assert TEXTS[1] not in _values(other) and _count(other) == "1"


def _values(tab):
    return tab.evaluate("() => [...document.querySelectorAll('#comment-list textarea')].map(t => t.value)")


@WIDTHS
def test_two_tabs_with_answers_saved_in_both_then_send_from_each(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        page.context.route("**/comments.json?view=poll*", lambda route: route.abort())
        _open(tmp_path, page, directory, width, _five())
        other = _two(page, width)
        new = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}

        def answer(tab, n):
            tab.locator(f'#comment-list [data-decision-say-ta="{new[n]}"]').fill(f"Saved answer {n}")
            tab.locator(f'#comment-list [data-comment-id="{new[n]}"] [data-note-action="add"]').click()
            tab.wait_for_timeout(1000)

        answer(page, 6)
        answer(other, 7)
        _poll(page)
        playwright.expect(page.locator("#send-count")).to_have_text("8", timeout=5000)
        assert _count(page) == "8"  # five typed, general feedback, and both tabs' saved answers
        _open_send(page, width)
        page.wait_for_timeout(500)
        window = page.locator("#sum-list").inner_text()
        assert all(text in window for text in [*TEXTS, "Saved answer 6", "Saved answer 7"])
        page.keyboard.press("Escape")
        assert _press_send(page, width) is None
        wait_sends(sends, 1)
        everything = [*TEXTS, GENERAL, "Saved answer 6", "Saved answer 7"]
        assert _went(directory) == sorted(everything)
        receipt = json.dumps(_rounds(directory)[0]["receipt"])
        assert all(text in receipt for text in everything)
        _poll(other)
        other.wait_for_timeout(500)
        answer(other, 8)
        playwright.expect(other.locator("#send-count")).to_have_text("1", timeout=5000)
        assert _count(other) == "1"  # nothing the first tab sent is offered again
        assert _press_send(other, width) is None
        wait_sends(sends, 2)
        assert _went(directory) == sorted([*everything, "Saved answer 8"])


def test_text_whose_card_is_gone_stays_in_view_and_is_not_counted(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        _open(tmp_path, page, directory, 1440, {"say:gone": "Typed on a deleted card", "gf": GENERAL})
        page.wait_for_function("() => document.getElementById('send-count').textContent === '1'")
        assert "Its card is no longer on this page." in _rail(page) and "Typed on a deleted card" in _rail(page)
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => /kept on this device/.test(document.getElementById('round-confirm-sub').textContent)")
        assert "1 kept on this device, not sent: its card is no longer on this page." in page.locator("#round-confirm-sub").text_content()
        assert _went(directory) == [GENERAL]
        page.locator("#round-cancel-btn").click()
        assert "Typed on a deleted card" in _rail(page)
        page.once("dialog", lambda d: d.accept())
        page.locator("#comment-list [data-kept-delete]").click()
        assert "Typed on a deleted card" not in _rail(page)


def test_a_failed_read_of_an_older_version_is_not_started_again_by_every_redraw(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, _sends):
        asked = []
        page.route("**/comments.json?view=old*", lambda route: (asked.append(1), route.abort())[1])
        _publish(tmp_path, directory, page.url.split("#")[0], "v2")
        base = page.url.split("#")[0]
        page.goto("about:blank")
        page.goto(base + "#view=review&v=v1", wait_until="networkidle")
        ready(page)
        feedback(page)
        first = len(asked)
        for _ in range(5):
            page.evaluate("() => { document.querySelector('#comment-list [data-section-toggle]').click(); }")  # draws the list again
            page.wait_for_timeout(200)
        assert first and len(asked) <= first + 1  # a poll may have come between, and tries once
        assert page.locator("#comment-list [data-section]").count()  # what is there is drawn, under "Loading feedback…"
        assert "Older cards are not loaded" in _rail(page)
