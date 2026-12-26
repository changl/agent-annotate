"""#40118: two separate browsers on one page, the whole list slowed to 12 s, a text left on a card of an older version."""

import json

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import _open_send, _page, _poll, _publish, _rounds, _store
from test_typed_text_never_lost import SLOW, _type

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

LEFT = "This was left on an older card."
ANSWERS = {1: "Yes, with the green one.", 2: "No, that is too late.", 3: "Only after the holiday."}


def _open(browser_page, base, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 960})
    page.set_default_timeout(20000)
    page.goto("about:blank")
    page.goto(base + "#view=review", wait_until="load")
    ready(page)
    feedback(page)
    return page


def _old_page(tmp_path):
    """One settled question of v1 that v2 does not ask again: the short list leaves it out."""
    directory = _page(tmp_path)
    store = json.loads((directory / "comments.json").read_text())
    store["anchors"]["d:old9"] = [dict(store["anchors"]["d:q9"][0], id="old-9", anchor_id="d:old9", number=109, status="addressed_by_agent", response_text="Done.")]
    (directory / "comments.json").write_text(json.dumps(store))
    return directory


def _another(tab):
    with tab.expect_popup() as popup:
        tab.evaluate("() => { window.open(location.href); }")
    other = popup.value
    other.set_viewport_size({"width": 1440, "height": 960})
    other.set_default_timeout(20000)
    other.wait_for_load_state("load")
    ready(other)
    feedback(other)
    return other


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
def test_one_press_sends_everything_once_and_both_browsers_show_it(tmp_path, monkeypatch, width):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        _publish(tmp_path, directory, base, "v2")
        page.evaluate("text => localStorage.setItem('annotate:drafts:/:review', JSON.stringify({ 'say:old-9': text }))", LEFT)
        page.context.add_init_script(SLOW)
        other_browser = page.context.browser.new_context()
        other_browser.add_init_script(SLOW)
        first, other = _open(page, base, width), _open(other_browser.new_page(), base, 1440)
        new = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        for n, text in ANSWERS.items():
            _type(first, first.locator(f'#comment-list [data-decision-say-ta="{new[n]}"]'), text)
            first.locator(f'#comment-list [data-comment-id="{new[n]}"] [data-note-action="add"]').click()
            first.wait_for_timeout(700)
        _poll(other)
        other.wait_for_timeout(1000)
        _open_send(first, width)
        first.locator("#round-submit-btn").click()
        first.wait_for_function("""() => document.getElementById('send-count').textContent === '0'
            && !document.querySelector('#round-confirm-backdrop.vis')""", timeout=5000)
        wait_sends(sends, 1)
        went = sorted(a["text"] for r in _rounds(directory) for a in r["answers"])
        assert len(_rounds(directory)) == 1 and went == sorted([*ANSWERS.values(), LEFT])
        _poll(other)
        other.wait_for_timeout(1500)
        for tab in (first, other):
            assert tab.locator("#send-count").text_content() == "0"
            assert tab.locator('#comment-list [data-section="ready"]').count() == 0
            assert LEFT not in tab.evaluate("() => [...document.querySelectorAll('textarea')].map(t => t.value).join(' ')")
        other_browser.close()


def test_a_long_read_of_the_whole_list_holds_up_nothing_and_lands(tmp_path, monkeypatch):
    """12 s for the whole list, longer than the 10 s of every other read."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        _publish(tmp_path, directory, base, "v2")
        page.context.add_init_script(SLOW)
        page = _open(page, base, 1440)
        asked = []
        page.on("response", lambda r: asked.append(r.url) if "comments.json" in r.url else None)
        page.locator('[data-section-toggle="earlier"]').click()
        page.wait_for_timeout(500)
        new = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        box = page.locator(f'#comment-list [data-decision-say-ta="{new[1]}"]')
        _type(page, box, ANSWERS[1])
        page.locator(f'#comment-list [data-comment-id="{new[1]}"] [data-note-action="add"]').click()
        page.wait_for_function("id => window.AnnotateDocs.findComment(id).decision?.round_pending && !window.AnnotateDocs.findComment(id).decision.pending", arg=new[1], timeout=2000)
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => document.getElementById('send-count').textContent === '0' && !document.querySelector('#round-confirm-backdrop.vis')", timeout=5000)
        wait_sends(sends, 1)
        assert any("view=page" in url for url in asked)  # the short list went on
        page.wait_for_function("() => !window.AnnotateDocs.store().partial", timeout=45000)
        assert page.locator('#comment-list [data-section="earlier"] .citem').count()
        assert page.locator("#send-count").text_content() == "0"


def test_a_tab_that_has_the_whole_list_saves_and_sends_without_waiting_for_it(tmp_path, monkeypatch):
    """A read of the whole list takes 12 s: neither a save nor a Send needs one."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        _publish(tmp_path, directory, base, "v2")
        page.reload(wait_until="networkidle")
        ready(page)
        feedback(page)
        page.locator('[data-section-toggle="earlier"]').click()
        page.wait_for_function("() => !window.AnnotateDocs.store().partial")
        page.evaluate(SLOW)  # from here on
        new = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        card = page.locator(f'#comment-list [data-comment-id="{new[1]}"]')
        _type(page, card.locator("[data-decision-say-ta]").first, ANSWERS[1])
        card.locator('[data-note-action="add"]').click()
        playwright.expect(card).to_contain_text(ANSWERS[1])
        page.wait_for_function("id => { const d = window.AnnotateDocs.findComment(id).decision; return d && d.round_pending && !d.pending; }", arg=new[1], timeout=2000)
        playwright.expect(page.locator("#send-count")).to_have_text("1")
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=8000)
        playwright.expect(page.locator("#send-count")).to_have_text("0")
        wait_sends(sends, 1)
        assert [a["text"] for r in _rounds(directory) for a in r["answers"]] == [ANSWERS[1]]
        page.wait_for_timeout(13000)  # its own slow read lands: nothing comes back
        assert page.locator("#send-count").text_content() == "0" and not page.evaluate("() => window.AnnotateDocs.store().partial")


def test_a_send_reads_the_whole_list_once_before_and_once_after_the_round(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        _publish(tmp_path, directory, base, "v2")
        page = _open(page, base, 1440)
        page.locator('[data-section-toggle="earlier"]').click()
        page.wait_for_function("() => !window.AnnotateDocs.store().partial")
        new = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        _type(page, page.locator(f'#comment-list [data-decision-say-ta="{new[1]}"]'), "Go now")
        seen, held = [], []
        page.on("request", lambda r: seen.append(r.url.split("/")[-1].split("?")[0]) if "comments.json" in r.url or "rounds/submit" in r.url else None)
        _open_send(page, 1440)
        page.wait_for_timeout(500)
        # The read after the round is slow; the page's own poll comes meanwhile and must not start another.
        page.route("**/api/rounds/submit*", lambda route: (page.route("**/comments.json*", lambda r: held.append(r)), route.continue_()))
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        wait_sends(sends, 1)
        _poll(page)
        page.wait_for_timeout(800)
        assert seen == ["comments.json", "submit", "comments.json"], seen
        page.unroute("**/comments.json*")
        held[0].continue_()
        page.wait_for_function("() => document.getElementById('send-count').textContent === '0'")
        assert [a["text"] for r in _rounds(directory) for a in r["answers"]] == ["Go now"]


SHOWN = """() => { const n = id => document.getElementById(id).textContent.trim();
    return { button: n('send-count'), bar: n('round-pending-n'), tab: window.AA.counts().review.pending, window: window.AA.send.plan().total }; }"""


def test_every_number_agrees_and_one_key_counts_the_cards_once(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(15000)
        feedback(page)

        def agree(n):
            page.wait_for_function("n => document.getElementById('send-count').textContent === n", arg=str(n))
            assert page.evaluate(SHOWN) == {"button": str(n), "bar": str(n), "tab": n, "window": n}
            page.wait_for_function("n => document.querySelectorAll('#comment-list [data-section=ready] .citem').length === n", arg=ready_cards[n])

        ready_cards = {0: 0, 1: 0, 2: 1, 3: 2}
        box = page.locator('#comment-list [data-decision-say-ta="question-1"]')
        agree(0)
        _type(page, box, "Go now")
        agree(1)
        # One key: every card is looked at once per document for the numbers, and once for "x of n decided".
        page.evaluate("""() => { window.__n = 0; const real = window.AnnotateDocs.sendables;
            window.AnnotateDocs.sendables = d => { __n++; return real(d); }; }""")
        page.keyboard.type("!")
        page.wait_for_timeout(500)
        assert page.evaluate("() => __n") == page.evaluate("() => window.AnnotateDocs.docs.length")
        page.locator('#comment-list [data-comment-id="question-2"] .decision-btn').first.click()
        agree(2)
        # Another computer answers a question: the number counts it after the page's next read.
        assert page.evaluate("""() => fetch('./api/comments/question-3/decision', { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ verdict: 'comment', text: 'From the other one', defer_push: true }) }).then(r => r.status)""") == 200
        _poll(page)
        page.wait_for_function("() => document.getElementById('send-count').textContent === '3'")
        assert page.evaluate(SHOWN) == {"button": "3", "bar": "3", "tab": 3, "window": 3}
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        wait_sends(sends, 1)
        agree(0)


def test_another_tab_never_takes_away_newer_words(tmp_path, monkeypatch):
    """Two tabs share the device: the second still holds the old text when the first types a new one."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        first = _open(page, base, 1440)
        box = '#comment-list [data-decision-say-ta="question-1"]'
        _type(first, first.locator(box), "Go now")
        second = _another(first)
        assert second.locator(box).input_value() == "Go now"
        _open_send(first, 1440)
        first.locator("#round-submit-btn").click()
        first.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        wait_sends(sends, 1)
        card = first.locator('#comment-list [data-comment-id="question-1"]')
        if not first.locator(box).count():
            first.evaluate("() => { document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click()); }")
            card.locator('[data-action="open-card"]').first.click()
        _type(first, first.locator(box).first, "Follow up with QA")
        _poll(second)
        second.wait_for_timeout(1500)
        stored = first.evaluate("() => localStorage.getItem('annotate:drafts:/:review')")
        assert "Follow up with QA" in stored
        assert first.locator(box).first.input_value() == "Follow up with QA"
        # A new "OK" after an older one that was sent: it stays, in both tabs, whatever is read.
        first.locator(box).first.fill("")
        _type(first, first.locator(box).first, "Go now")
        third = _another(first)
        first.locator(box).first.fill("")
        third.wait_for_timeout(500)
        _poll(third)
        third.wait_for_timeout(1500)
        assert "Go now" in third.evaluate("() => [...document.querySelectorAll('#comment-list textarea')].map(t => t.value)")


def test_a_reply_on_a_card_the_new_version_left_out_goes_with_one_press(tmp_path, monkeypatch):
    """The read before the Send brings v2, whose short list has no such card: its saved reply is in no list."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        page.set_default_timeout(15000)
        feedback(page)
        page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
        card = page.locator('#comment-list [data-comment-id="old-9"]')
        if not card.locator("textarea").count():
            card.locator(".citem-line-q").click()
        _type(page, card.locator("textarea").first, LEFT)
        _publish(tmp_path, directory, page.url.split("#")[0], "v2")
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        wait_sends(sends, 1)
        assert [a["text"] for r in _rounds(directory) for a in r["answers"]] == [LEFT]
        page.wait_for_function("() => document.getElementById('send-count').textContent === '0'")


# The list this tab keeps, and the whole list as the server has it now.
KEPT = """async () => { const own = d => JSON.stringify([d.anchors, d.archived, d.current_version, d.store_mark]);
    await window.AnnotateDocs.reload(); // shows what the tab read last
    return [own(window.AnnotateDocs.store()), own(await (await fetch('./comments.json?view=poll')).json())]; }"""


def test_a_tab_with_the_whole_list_asks_only_for_what_changed(tmp_path, monkeypatch):
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        _publish(tmp_path, directory, base, "v2")
        page = _open(page, base, 1440)
        page.locator('[data-section-toggle="earlier"]').click()
        page.wait_for_function("() => !window.AnnotateDocs.store().partial")
        new = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}
        asked = []
        page.on("request", lambda r: asked.append(r.url.split("view=")[-1]) if "/comments.json" in r.url else None)

        def server(method, path, data):
            answer = page.request.fetch(base + path, method=method, data=data)
            assert answer.ok, answer.text()
            return answer.json()

        def kept():
            asked.clear()
            _poll(page)
            page.wait_for_timeout(300)
            assert asked and set(asked) == {"changed"}, asked
            mine, whole = page.evaluate(KEPT)
            assert mine == whole
        kept()  # nothing changed
        note = server("POST", "api/comments", {"anchor_id": "s:later", "text": "From another computer", "version": "v2"})
        kept()
        server("PUT", f"api/comments/{note['id']}", {"text": "Edited there"})
        server("POST", f"api/comments/{new[2]}/reply", {"text": "A note there"})
        kept()
        server("DELETE", f"api/comments/{note['id']}", None)
        kept()
        # A Send from this tab goes the same way, and the other computer's note goes with it.
        _type(page, page.locator(f'#comment-list [data-decision-say-ta="{new[1]}"]'), "Go now")
        asked.clear()
        _open_send(page, 1440)
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        wait_sends(sends, 1)
        page.wait_for_function("() => document.getElementById('send-count').textContent === '0'")
        assert set(asked) == {"changed"}, asked
        kept()
        # An answer made for another list is not put on this one: the tab reads all of it.
        server("POST", "api/comments", {"anchor_id": "s:last", "text": "One more", "version": "v2"})
        page.route("**/comments.json?view=changed", lambda r: r.fulfill(json={
            "schema_version": 2, "anchors": {}, "archived": {}, "changed_from": "another", "store_mark": "later", "order": {"anchors": []}}), times=1)
        asked.clear()
        _poll(page)
        page.wait_for_timeout(500)
        assert asked == ["changed", "poll"], asked
        mine, whole = page.evaluate(KEPT)
        assert mine == whole and json.loads(mine)[0]


# Once the server has answered this tab's own save (or Send), every read of the list fails in it.
CUT = """own => { const real = window.fetch; let cut = window.__cut = { on: false, reads: 0 };
    window.fetch = async (url, options = {}) => {
        if (cut.on && String(url).includes('comments.json')) throw new TypeError('cut off');
        const answer = await real(url, options);
        if (String(url).includes('comments.json')) cut.reads++;
        if (own === 'api/rounds/submit' && window.__first && String(url).includes(own)) { // the list is read before the Send's own answer is
            cut.reads = 0;
            document.dispatchEvent(new Event('visibilitychange'));
            await new Promise(go => setTimeout(go, 1000));
            cut.early = cut.reads;
        }
        if (options.method && !cut.done && String(url).includes(own)) cut.on = true;
        return answer;
    }; }"""


@pytest.mark.parametrize("own", ["comment", "answer", "note", "edit", "delete", "send", "send, answered late"])
@pytest.mark.parametrize("there", ["nothing", "changed", "put back"])
def test_the_tabs_own_change_never_hides_another_one_of_the_same_card(tmp_path, monkeypatch, own, there):
    """The list this tab asks about is the one the server sent, not the one with its own save, edit, delete or Send in it."""
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_old_page(tmp_path)) as (page, directory, _, sends):
        base, file = page.url.split("#")[0], directory / "comments.json"
        _publish(tmp_path, directory, base, "v2")
        page = _open(page, base, 1440)
        page.on("dialog", lambda d: d.accept())
        new = {c["number"]: c["id"] for c in _store(directory) if c["version"] == "v2"}

        def server(method, path, data=None):
            answer = page.request.fetch(base + path, method=method, data=data)
            assert answer.ok, answer.text()
            return answer.json()

        def card(cid):
            return page.locator(f'#comment-list [data-comment-id="{cid}"]')

        def write(text):  # a comment on a paragraph of the document
            page.frame_locator("#content-frame").get_by_text("Build passed on both machines.").first.click()
            page.locator("#popover.vis").wait_for()
            _type(page, page.locator("#pop-ta"), text)
            page.locator("#pop-save").click()

        def until(ready):
            for _ in range(100):
                if ready(_store(directory)):
                    return page.wait_for_timeout(500)
                page.wait_for_timeout(50)
            raise AssertionError("not saved")

        if own in ("edit", "delete"):
            write("Mine")
            until(lambda cards: any(c.get("text") == "Mine" for c in cards))
        if own == "note":
            server("POST", f"api/comments/{new[1]}/decision", {"verdict": "comment", "text": "Before"})
        page.evaluate("() => window.AnnotateDocs.reload()")
        page.locator('[data-section-toggle="earlier"]').click()
        page.wait_for_function("() => !window.AnnotateDocs.store().partial")
        feedback(page)
        before = file.read_text()
        cid = next((c["id"] for c in _store(directory) if c.get("text") == "Mine"), new[1])
        late = "late" in own
        page.evaluate("first => { window.__first = first; }", late)
        own = own.split(",")[0]
        page.evaluate(CUT, "api/rounds/submit" if own == "send" else "api/comments")
        if own == "comment":
            write("Mine")
            until(lambda cards: any(c.get("text") == "Mine" for c in cards))
            cid = next(c["id"] for c in _store(directory) if c.get("text") == "Mine")
        elif own in ("answer", "note", "send"):
            if own == "note":
                card(cid).locator('[data-action="open-card"]').first.click()
            _type(page, card(cid).locator("[data-decision-say-ta]").first, "Own words")
            if own == "send":
                _open_send(page, 1440)
                page.locator("#round-submit-btn").click()
                wait_sends(sends, 1)
                page.wait_for_timeout(500)
            else:
                card(cid).locator('[data-note-action="add"]').click()
            until(lambda cards: "Own words" in json.dumps(cards))
        elif own == "edit":
            card(cid).locator('[data-action="edit"]').dispatch_event("click")
            _type(page, card(cid).locator(".edit-ta"), " more")
            card(cid).locator('[data-action="edit-save"]').click()
            until(lambda cards: any(c.get("text") == "Mine more" for c in cards))
        else:
            card(cid).locator('[data-action="delete"]').dispatch_event("click")
            until(lambda cards: all(c["id"] != cid for c in cards))
        if there == "put back":  # everything exactly as it was before this tab's change
            file.write_text(before)
        elif there == "changed" and own == "comment":
            server("DELETE", f"api/comments/{cid}")
        elif there == "changed" and own == "delete":
            server("POST", "api/comments", {"anchor_id": "s:checks", "text": "Written there", "version": "v2"})
        elif there == "changed" and own == "edit":
            server("PUT", f"api/comments/{cid}", {"text": "Edited there"})
        elif there == "changed":
            server("POST", f"api/comments/{cid}/reply", {"text": "A note there"})
        assert page.evaluate("() => window.__cut.on") and (not late or page.evaluate("() => window.__cut.early"))
        look = """id => { const s = window.AnnotateDocs.store(); const c = Object.values(s.anchors).flat().find(c => c.id === id);
            return JSON.stringify([s.store_mark, c.flagged_at, c.delivery_id, (c.decision || {}).round_pending, (c.replies || []).map(r => r.sent_at)]); }"""
        print("KEPT ", page.evaluate(look, cid))
        fresh = page.request.get(base + "comments.json?view=poll").json()
        c = next(c for items in fresh["anchors"].values() for c in items if c["id"] == cid)
        print("SERVER", json.dumps([fresh["store_mark"], c.get("flagged_at"), c.get("delivery_id"), (c.get("decision") or {}).get("round_pending")]))
        page.evaluate("() => Object.assign(window.__cut, { on: false, done: true })")
        asked = []
        page.on("request", lambda r: asked.append(r.url.split("view=")[-1]) if "/comments.json" in r.url else None)
        _poll(page)
        page.wait_for_timeout(500)
        assert asked and set(asked) == {"changed"}, asked
        kept, whole = page.evaluate(KEPT)
        print('AFTER', page.evaluate(look, cid))
        assert kept == whole and not late
        if own == "comment" and there != "nothing":
            playwright.expect(card(cid)).to_have_count(0)
            assert page.locator("#send-count").text_content() == "0"
