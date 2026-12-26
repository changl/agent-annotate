"""#40118: one whole evening on one page, in one run: two desk tabs and a phone, slow saves and reads, typing that goes
on during a save, a note edited while a read lands, Send, resolved cards, two new versions, a Refresh and a reload.

It must hold that every text typed was sent once or can still be read, nothing goes out twice, no sent item is shown
as unsent after a tab's next read, and each tab's Send number is what is unsent. All that is wrong is reported at once.
"""

import json

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import N, _agent, _box, _card, _open_send, _page, _publish, _rounds, _store

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

# Reads and saves as slow as the page is told; the whole list always takes 12 s. The page's own limits still apply.
SLOW = """(() => { const real = window.fetch;
  window.fetch = async (url, options = {}) => {
    const u = String(url && url.url || url), at = window.top.__slow || {};
    const ms = /comments\\.json.*view=poll/.test(u) ? 12000 : /comments\\.json/.test(u) ? at.read || 0 : options.method === 'POST' ? at.save || 0 : 0;
    if (ms) await new Promise((go, stop) => { const t = setTimeout(go, ms), s = options.signal;
      if (s) s.addEventListener('abort', () => { clearTimeout(t); stop(s.reason); }); });
    return real(url, options);
  }; })();"""
ONE, ONE_ON = "Paint the gate green before the weekend.", "And oil the hinge while the paint is wet."
THREE, THREE_ON = "Move the bench under the old tree.", " It should face the pond, not the road."
FOUR, FIVE = "Only if the shed key turns up again.", "Order two bags of gravel for the path."
KEPT, LATER = "I am not done with this thought about the fence", "Ask the neighbour about the ladder."


def _opened(page, width):
    page.set_viewport_size({"width": width, "height": 960})
    page.set_default_timeout(20000)
    page.wait_for_load_state("networkidle")
    ready(page)
    feedback(page)
    return page


def _slow(tab, **ms):
    tab.evaluate("ms => { window.__slow = ms; }", ms)


def _type(tab, box, text):
    box.click()
    tab.keyboard.press("ControlOrMeta+End")
    tab.keyboard.type(text, delay=15)


def _add(tab, n):
    _card(tab, n).locator('[data-note-action="add"]').click()


def _next_read(tab):
    tab.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    tab.wait_for_timeout(1800)


def _unsent(directory):
    """The questions with something of the reviewer's that the server has not sent, once each."""
    return {c["number"] for c in _store(directory) if (c.get("decision") or {}).get("round_pending")
            or any("sent_at" in r and not r["sent_at"] for r in c.get("replies") or [])}


def _readable(tab):
    row = tab.locator("#typed-here > .gf-row")
    if row.count() and row.get_attribute("aria-expanded") == "false":
        row.dispatch_event("click")
        tab.wait_for_timeout(200)
    return tab.evaluate("""() => [document, document.getElementById('content-frame').contentDocument].map(d =>
        d.body.innerText + ' ' + [...d.querySelectorAll('textarea')].map(t => t.value).join(' ')).join(' ')""")


def _said(directory):
    return [a["text"] or "" for r in _rounds(directory) for a in r["answers"]]


def test_a_whole_evening_on_two_desk_tabs_and_a_phone(tmp_path, monkeypatch):
    wrong = []

    def check(ok, *what):
        if not ok:
            wrong.append(" ".join(str(w) for w in what))

    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=_page(tmp_path)) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        page.context.add_init_script(SLOW)
        page.reload(wait_until="networkidle")
        a = _opened(page, 1440)
        with a.expect_popup() as popup:
            a.evaluate("() => { window.open(location.href); }")
        b = _opened(popup.value, 1440)
        mobile = page.context.browser.new_context(viewport={"width": 390, "height": 960})
        mobile.add_init_script(SLOW)
        phone = mobile.new_page()
        phone.goto(base, wait_until="networkidle")
        phone = _opened(phone, 390)
        tabs = {"first tab": a, "second tab": b, "phone": phone}

        def numbers(when, drafts=None):
            for name, tab in tabs.items():
                _next_read(tab)
                shown = tab.locator("#send-count").text_content()
                want = len(_unsent(directory)) + (drafts or {}).get(name, 0)
                check(shown == str(want), f"{when}: the {name} says Send {shown}, unsent are {want}")

        # Six answers. The first is typed on while its save is on its way.
        _slow(a, save=3000, read=2000)
        _type(a, _box(a, 1), ONE)
        _add(a, 1)
        a.wait_for_timeout(400)
        _type(a, _box(a, 1), " " + ONE_ON)
        a.wait_for_timeout(6500)
        check(ONE_ON in _readable(a), "typed on during the save: gone from the first tab")
        box = _box(a, 1)
        if ONE_ON not in box.input_value():
            _type(a, box, ONE_ON)
        _add(a, 1)
        a.wait_for_timeout(6000)
        _slow(a)
        _card(a, 2).locator('[data-decision-action="custom"][data-option-id="now"]').click()

        # A note edited with the pencil while the read after its save lands.
        _slow(b, read=4000)
        _type(b, _box(b, 3), THREE)
        _add(b, 3)
        b.wait_for_timeout(700)
        _box(b, 3)
        _card(b, 3).locator('[data-note-action="edit"]').first.click()
        _type(b, _card(b, 3).locator('[data-note-edit="question-3"]'), THREE_ON)
        b.wait_for_timeout(5000)
        check(THREE + THREE_ON in _readable(b), "the note edited during a slow read: gone from the second tab")
        save = _card(b, 3).locator('[data-note-action="save"]')
        check(save.count() == 1, "the note editor closed by itself")
        if save.count():
            save.click()
        b.wait_for_timeout(5000)
        _slow(b)
        _type(b, _box(b, 4), FOUR)
        _card(b, 4).locator('[data-decision-action="custom"][data-option-id="later"]').click()
        _type(phone, _box(phone, 5), FIVE)
        _add(phone, 5)
        phone.wait_for_timeout(800)
        _card(phone, 6).locator('[data-decision-action="custom"][data-option-id="now"]').click()
        phone.wait_for_timeout(800)
        _type(phone, _box(phone, 7), KEPT)  # never saved, never sent
        check(_unsent(directory) == {1, 2, 3, 4, 5, 6}, "saved before Send:", sorted(_unsent(directory)))
        numbers("before Send", {"phone": 1})

        # Send from the first tab while the whole list is being read in it.
        a.evaluate("() => { window.AnnotateDocs.reload(); }")
        _open_send(a, 1440)
        a.locator("#round-submit-btn").click()
        a.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=40000)
        wait_sends(sends, 1)
        check(not _unsent(directory), "after Send the server still has unsent:", sorted(_unsent(directory)))
        numbers("after Send", {"phone": 1})

        # The agent resolves the six and publishes twice.
        rest = set(range(7, N + 1))
        _publish(tmp_path, directory, base, "v2", numbers=rest)
        for n in range(1, 7):
            _agent(base, f"api/comments/question-{n}", {"status": "resolved_in_version", "resolved_in_version": "v2",
                                                        "resolution_anchor_id": "s:checks"}, method="PUT")
        _publish(tmp_path, directory, base, "v3", numbers=rest)
        _next_read(a)
        a.locator("#aa-fresh").click()
        b.reload(wait_until="networkidle")
        _opened(b, 1440)
        a.wait_for_timeout(1000)
        for tab in (a, b):  # an older part of the page asks for the whole list, which takes 12 s
            earlier = tab.locator('[data-section-toggle="earlier"]')
            if earlier.count():
                earlier.click()
        a.wait_for_timeout(13000)
        numbers("after two versions", {"phone": 1})

        # One more answer from the second tab: it goes, and nothing else goes with it.
        seventh = next(c["id"] for c in _store(directory) if c["version"] == "v3" and c["number"] == 8)
        _type(b, b.locator(f'#comment-list [data-decision-say-ta="{seventh}"]'), LATER)
        b.wait_for_timeout(300)
        _open_send(b, 1440)
        b.locator("#round-submit-btn").click()
        b.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')", timeout=40000)
        wait_sends(sends, 2)
        numbers("after the second Send", {"phone": 1})

        said = _said(directory)
        check(len(_rounds(directory)) == 2, "rounds:", len(_rounds(directory)))
        check([t for t in said if LATER in t] == [t for r in _rounds(directory)[1:] for t in [x["text"] for x in r["answers"]]],
              "the second Send carried:", json.dumps([a["text"] for r in _rounds(directory)[1:] for a in r["answers"]]))
        everywhere = " ".join(_readable(tab) for tab in tabs.values())
        for text in (ONE, ONE_ON, THREE + THREE_ON, FOUR, FIVE, LATER):
            count = sum(t.count(text) for t in said)
            check(count == 1, f"sent {count} times:", text)
            check(count or text in everywhere, "neither sent nor readable:", text)
        check(not any(KEPT in t for t in said) and KEPT in _readable(phone), "the unfinished thought is not on the phone any more")
        # A card's answer and its note are two lines of one question; no line of a question goes twice.
        lines = [(x["number"], x["text"]) for r in _rounds(directory) for x in r["answers"]]
        check(len(lines) == len(set(lines)), "a line went twice:", lines)
        for name, tab in tabs.items():
            ready_section = tab.locator('#comment-list [data-section="ready"] .citem')
            allowed = 1 if name == "phone" else 0
            check(ready_section.count() <= allowed, f"the {name} still shows as unsent:", ready_section.all_inner_texts())
            lost = tab.locator("[data-typed-lost]").all_inner_texts()
            check(not lost, f"the {name} says not saved of:", lost)
        mobile.close()
    assert not wrong, "\n".join(wrong)
