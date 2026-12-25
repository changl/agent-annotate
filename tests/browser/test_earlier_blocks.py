"""7csf: Earlier feedback with thousands of cards opens at once and still reaches every card.

FLD holds 12k earlier cards. Drawing them all at once froze the page 4-10 s, on
every open once the section was left open. Now the section draws its cards in
blocks: those on screen at once, the rest in the background, and the browser
skips laying out blocks off screen. Nothing the reviewer sees changes: the count,
every card in the page (find-in-page), a jump to any card,
however deep, and the rail's place across a Refresh.
"""

import json

import pytest
from test_keep_drafts import _directory, _session
from test_page_budget import _long_history

playwright = pytest.importorskip("playwright.sync_api")

EARLIER = "#comment-list section[data-section=earlier]"
# Every card the section counts is in the page.
ALL_DRAWN = f"""() => !document.querySelector('#comment-list .earlier-block[data-block], #comment-list [role=status]')
  && document.querySelectorAll('{EARLIER} .citem').length === Number(document.querySelector('{EARLIER} .sec-hdr .badge').textContent)"""
IDS = f"() => [...document.querySelectorAll('{EARLIER} .citem')].map(e => e.dataset.commentId)"
# Waits until the rail has stopped scrolling, then says where the card sits in it.
LANDED = """async id => {
  const body = document.getElementById('drawer-body');
  for (let last = -1, same = 0; same < 10;) {
    await new Promise(r => requestAnimationFrame(r));
    if (body.scrollTop === last) same++; else { same = 0; last = body.scrollTop; }
  }
  const el = document.querySelector('#comment-list [data-comment-id="' + CSS.escape(id) + '"]');
  const r = el.getBoundingClientRect(), v = body.getBoundingClientRect();
  return {inView: r.top >= v.top - 1 && r.bottom <= v.bottom + 1, highlighted: el.classList.contains('hl'), top: r.top - v.top};
}"""
# The card at the top of the rail and its offset there.
TOP = """() => { const v = document.getElementById('drawer-body').getBoundingClientRect();
  const el = [...document.querySelectorAll('#comment-list .citem')].find(e => e.getBoundingClientRect().bottom > v.top + 1);
  return [el.dataset.commentId, Math.round(el.getBoundingClientRect().top - v.top)]; }"""
# Keeps, for each Earlier block, the words it held until its cards were drawn and those cards.
WATCH_WORDS = """() => {
  window.blockWords = new Map();
  window.blockWordsWatch?.disconnect();
  window.blockWordsWatch = new MutationObserver(records => { for (const r of records) {
    if (!r.target.classList?.contains('earlier-block')) continue;
    const cards = [...r.addedNodes].filter(n => n.nodeType === 1 && n.classList.contains('citem'));
    const words = [...r.removedNodes].filter(n => n.nodeType === 3).map(n => n.data).join('');
    if (cards.length) blockWords.set(r.target, {words, cards});
  } });
  blockWordsWatch.observe(document.getElementById('comment-list'), {childList: true, subtree: true});
}"""
# Each drawn card's innerText, in order, against the words its block held before:
# equal but for whitespace and case (find ignores both; text-transform changes case).
# A "Show more" a measure revealed is left out: the clamp it answers is a measure of
# the drawn card's layout, which the words of a block not laid out cannot have.
WORDS_MATCH = """() => {
  const flat = s => s.replace(/\\s+/g, '').toLowerCase();
  const blocks = [...document.querySelectorAll('#comment-list .earlier-block')];
  const clamps = [...document.querySelectorAll('#comment-list .earlier-block .decision-excerpt-more:not([hidden])')];
  blocks.forEach(b => { b.style.contentVisibility = 'visible'; });
  clamps.forEach(b => { b.hidden = true; });
  const out = {blocks: blocks.length, held: 0, cards: 0, clamps: clamps.length, bad: []};
  for (const [block, {words, cards}] of blockWords) {
    if (!block.isConnected) continue;
    out.held++;
    let rest = flat(words);
    for (const card of cards) {
      const shown = flat(card.innerText);
      out.cards++;
      if (!rest.startsWith(shown)) { out.bad.push({card: card.dataset.commentId, shown, held: rest.slice(0, shown.length + 60)}); rest = ''; break; }
      rest = rest.slice(shown.length);
    }
    if (rest) out.bad.push({after: cards.at(-1).dataset.commentId, extra: rest.slice(0, 200)});
  }
  clamps.forEach(b => { b.hidden = false; });
  blocks.forEach(b => { b.style.contentVisibility = ''; });
  return out;
}"""


@pytest.mark.parametrize("ipad", [False, True], ids=["desktop-chrome", "ipad-webkit"])
def test_earlier_feedback_reaches_every_card_and_a_deep_jump_lands(tmp_path, ipad):
    directory = _directory(tmp_path)
    _long_history(directory, 600)  # 24 blocks of cards from an older version
    with _session(tmp_path, directory, ipad=ipad) as (page, _base, _):
        rail = page.locator("#comment-list")
        toggle = rail.locator('[data-section-toggle="earlier"]')
        toggle.click()
        page.wait_for_function(ALL_DRAWN)
        ids = page.evaluate(IDS)
        assert len(ids) == len(set(ids)) == int(toggle.locator(".badge").inner_text()) >= 600

        # #40128: left open, it is closed on the next visit; a press brings every card again.
        page.reload(wait_until="networkidle")
        assert toggle.get_attribute("aria-expanded") == "false"
        toggle.click()
        page.locator(f"{EARLIER} .citem").first.wait_for()
        page.wait_for_function(ALL_DRAWN)
        assert page.evaluate(IDS) == ids

        # A jump redraws the rail, so the deepest card is not drawn when it starts;
        # it still lands on the card, as the document's "Back to #N" does.
        deep = ids[-1]
        frame = page.locator("#content-frame").element_handle().content_frame()
        frame.evaluate("id => parent.postMessage({type: 'annotate:back-to-card', commentId: id}, location.origin)", deep)
        rail.locator(f'[data-comment-id="{deep}"]').wait_for()
        where = page.evaluate(LANDED, deep)
        assert where["inView"] and where["highlighted"], where
        page.wait_for_function(ALL_DRAWN)
        assert page.evaluate(IDS) == ids


def test_refresh_keeps_the_rail_on_the_same_earlier_card(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 600)
    with _session(tmp_path, directory) as (page, _base, _):
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function(ALL_DRAWN)
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 12000; }")
        page.wait_for_timeout(300)
        before = page.evaluate(TOP)
        page.evaluate("() => AnnotateDocs.reload()")
        page.wait_for_timeout(500)
        page.wait_for_function("() => !document.querySelector('#comment-list [role=status]')")
        page.wait_for_timeout(300)
        assert page.evaluate(TOP) == before


def test_previous_card_key_takes_the_rail_to_the_last_earlier_card(tmp_path):
    # PR #243 review: A on a general card redrew the rail, then looked for the
    # card in a block the redraw had emptied; it was highlighted but off screen.
    directory = _directory(tmp_path)
    _long_history(directory, 600)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["general:v0"] = [{
        "id": "last-general", "anchor_id": "general:v0", "version": "v0", "author": "agent:old",
        "status": "addressed_by_agent", "created_at": "2026-09-30T10:00:00Z", "text": "General feedback on v0."}]
    path.write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, _base, _):
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function(ALL_DRAWN)
        assert page.evaluate(IDS)[-1] == "last-general"
        page.keyboard.press("a")  # no card active: Previous goes to the last one
        where = page.evaluate(LANDED, "last-general")
        assert where["inView"] and where["highlighted"], where


def test_find_in_page_reaches_every_earlier_card_from_the_first_frame(tmp_path):
    # PR #243 review: right after a reopen the deep cards were not in the page
    # yet, so the browser's find missed them. Their words are there at once.
    directory = _directory(tmp_path)
    _long_history(directory, 600)
    with _session(tmp_path, directory) as (page, _base, _):
        toggle = page.locator('#comment-list [data-section-toggle="earlier"]')
        toggle.click()
        page.wait_for_function(ALL_DRAWN)
        deep = page.locator(f"{EARLIER} .citem.is-line").last.get_attribute("data-comment-id")
        words = page.locator(f'{EARLIER} [data-comment-id="{deep}"] .citem-line-q').text_content()  # "Old question N?"
        assert words.startswith("Old question ")
        toggle.click()
        # Reopen and search in the same task, before the browser draws a frame.
        found = page.evaluate("""([words, deep]) => {
          document.querySelector('[data-section-toggle="earlier"]').click();
          const drawn = !!document.querySelector('#comment-list [data-comment-id="' + CSS.escape(deep) + '"]');
          getSelection().removeAllRanges();
          return {drawn, found: window.find(words, true, false, true)};
        }""", [words, deep])
        assert found == {"drawn": False, "found": True}, found
        page.wait_for_function(ALL_DRAWN)
        assert page.evaluate("w => { getSelection().removeAllRanges(); return window.find(w, true, false, true); }", words)


def test_refresh_keeps_every_card_on_screen_in_place_on_every_frame(tmp_path):
    # PR #243 review: Refresh made new blocks, which the browser left undrawn for
    # a frame (the cards on screen blinked), and their copied heights drifted.
    directory = _directory(tmp_path)
    _long_history(directory, 600)
    with _session(tmp_path, directory) as (page, _base, _):
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function(ALL_DRAWN)
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 12000; }")
        page.wait_for_timeout(300)
        frames = page.evaluate("""async () => {
          const body = document.getElementById('drawer-body'), v = body.getBoundingClientRect();
          const seen = () => [10, 200, 400, 600, 800].map(y => {
            const card = document.elementFromPoint(v.left + 60, v.top + y)?.closest('.citem');
            return card && [card.dataset.commentId, card.getBoundingClientRect().top - v.top];
          });
          const frames = [seen()], old = document.querySelector('#sec-body-earlier .citem');
          document.getElementById('aa-fresh').click();
          for (let after = 0, i = 0; after < 20 && i < 600; i++) {
            await new Promise(requestAnimationFrame);
            frames.push(seen());
            if (!old.isConnected) after++; // the rail was drawn again
          }
          return {frames, redrawn: !old.isConnected};
        }""")
        assert frames["redrawn"]
        frames = frames["frames"]
        assert all(frames[0]), frames[0]
        assert all(f == frames[0] for f in frames), [f for f in frames if f != frames[0]][:3]


def _varied_history(directory):
    """Earlier cards in the states a card can show or hide words in."""
    _long_history(directory, 120)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    card = {c["id"]: c for area in ("anchors", "archived") for cards in store[area].values() for c in cards}
    agent = lambda text: {"author": "agent:old", "text": text, "ts": "2026-09-02T08:00:00Z"}  # noqa: E731
    # One-line cards: a vote another decision in Plans replaced, other answers and none.
    card["old-0"]["catalog_plan"] = "scratch-plan"
    card["old-0"]["decision"] = {**card["old-0"]["decision"], "catalog_conflict": True}
    card["old-2"]["decision"] = {"verdict": "select", "text": "Selected: The second way", "by": "reviewer@example.com", "at": "2026-09-01T10:00:00Z"}
    card["old-4"]["decision"] = {"verdict": "comment", "text": "Keep both & say why", "by": "reviewer@example.com", "at": "2026-09-01T10:00:00Z"}
    del card["old-6"]["decision"]
    card["old-8"].update(status="resolved_in_version", resolved_in_version="v1")
    del card["old-8"]["decision"]
    # Archived cards: reply groups (one stays closed, one is opened), an answer to change, the agent's response.
    card["old-1"]["replies"] = [agent("ClosedGroupReply one."), agent("ClosedGroupReply two."), agent("Last reply shown.")]
    card["old-3"]["replies"] = [agent("OpenedGroupReply one."), agent("Last reply on the opened card.")]
    card["old-5"].update(response_text="Agent response <in> words.", anchor_label="Section 5",
                         target={"selected_quote": "the quoted phrase"})
    card["old-7"]["decision"] = {"verdict": "changes", "text": "Change the title", "by": "reviewer@example.com", "at": "2026-09-01T10:00:00Z"}
    # A plain comment long enough to be clamped, with a reply.
    del card["old-9"]["decision_request"], card["old-9"]["decision"]
    card["old-9"].update(text="A long note line.\n" * 30, replies=[agent("Reply to the long note.")])
    path.write_text(json.dumps(store))


def test_earlier_cards_not_drawn_hold_the_words_their_drawn_cards_show(tmp_path):
    # PR #243 second review: the words a block held until drawn were written apart
    # from the card markup, so find missed a one-line card's Plans message and
    # matched replies in a closed group. Now they are the drawn cards' own words.
    directory = _directory(tmp_path)
    _varied_history(directory)
    with _session(tmp_path, directory) as (page, _base, _):
        toggle = page.locator('#comment-list [data-section-toggle="earlier"]')
        page.evaluate(WATCH_WORDS)
        toggle.click()
        page.wait_for_function(ALL_DRAWN)
        # The states are drawn as the fixture means them.
        assert "A newer decision is current in Plans" in page.locator(f'{EARLIER} [data-comment-id="old-0"]').inner_text()
        assert page.locator(f'{EARLIER} [data-comment-id="old-1"] .earlier-list[hidden]').text_content().count("ClosedGroupReply") == 2
        assert page.locator(f'{EARLIER} [data-comment-id="old-3"] .earlier-list[hidden]').count() == 1
        match = page.evaluate(WORDS_MATCH)
        assert match["bad"] == [] and match["held"] == match["blocks"] == 5, match
        assert match["cards"] == int(toggle.locator(".badge").inner_text()), match

        # One reply group opened, then Earlier closed and opened again; find runs
        # before any block is drawn again, as the review's search did.
        page.locator(f'{EARLIER} [data-comment-id="old-3"] [data-action="earlier"]').click()
        toggle.click()
        page.evaluate(WATCH_WORDS)
        found = page.evaluate("""() => {
          document.querySelector('[data-section-toggle="earlier"]').click();
          const find = w => { getSelection().removeAllRanges(); return window.find(w, true, false, true); };
          return ['A newer decision is current in Plans', 'ClosedGroupReply', 'OpenedGroupReply one.', 'Agent response <in> words.'].map(find);
        }""")
        assert found == [True, False, True, True], found
        page.wait_for_function(ALL_DRAWN)
        match = page.evaluate(WORDS_MATCH)
        assert match["bad"] == [] and match["held"] == match["blocks"] == 5, match
        assert match["clamps"] == 1, match  # old-9's note, measured as cut


def test_a_closed_menu_is_never_found_in_a_block_not_drawn(tmp_path):
    # PR #243 third review: a click on another heading redrew the rail while a deep
    # card's menu was open; the click then closed the menu, but the block not drawn
    # yet kept its words, so find selected "View resolution in v1".
    directory = _directory(tmp_path)
    _long_history(directory, 120)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["s:old98"][0].update(status="resolved_in_version", resolved_in_version="v1", resolution_anchor_id="s:checks")
    path.write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, _base, _):
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function(ALL_DRAWN)
        menu = page.locator(f'{EARLIER} [data-comment-id="old-98"] [data-action="menu"]')
        menu.scroll_into_view_if_needed()
        menu.click()
        assert page.locator('.citem-menu[data-menu-for="old-98"]').is_visible()
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
        found = page.evaluate("""() => {
          document.querySelector('#comment-list [data-section-toggle]:not([data-section-toggle="earlier"])').click();
          const drawn = !!document.querySelector('#comment-list [data-comment-id="old-98"]');
          getSelection().removeAllRanges();
          return {drawn, found: window.find('View resolution in v1', true, false, true)};
        }""")
        assert found == {"drawn": False, "found": False}, found
        page.wait_for_function(ALL_DRAWN)
        assert page.locator('.citem-menu[data-menu-for="old-98"]').is_hidden()


def test_earlier_times_follow_a_time_zone_change_without_reload(tmp_path):
    # PR #243 third review: one formatter was kept for good, so after the computer's
    # time zone changed Earlier kept the old zone's times until a reload.
    directory = _directory(tmp_path)
    _long_history(directory, 30)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    del store["anchors"]["s:old0"][0]["decision_request"], store["anchors"]["s:old0"][0]["decision"]  # a plain note shows its time
    path.write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, _base, _):
        cdp = page.context.new_cdp_session(page)
        when = """() => new Date('2026-09-01T09:00:00Z').toLocaleString(undefined, {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'})"""
        card = page.locator(f'{EARLIER} [data-comment-id="old-0"]')
        toggle = page.locator('#comment-list [data-section-toggle="earlier"]')
        shown = []
        for zone in ("America/Los_Angeles", "Pacific/Honolulu"):
            cdp.send("Emulation.setTimezoneOverride", {"timezoneId": zone})
            if shown:
                toggle.click()  # closes Earlier, to open it again in the new zone
            toggle.click()
            page.wait_for_function(ALL_DRAWN)
            shown.append(page.evaluate(when))
            assert shown[-1] in card.inner_text(), (zone, shown[-1], card.inner_text())
        assert shown[0] != shown[1], shown
