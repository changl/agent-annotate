"""7csf, #40128: Earlier feedback with thousands of cards opens at once.

FLD holds 27,000 earlier cards. They come from the server 50 at a time (test_earlier_pages.py); here: the way back to a card
far up or down the list, the keys for the previous and next card, and the rail's place across a Refresh.
"""

import json

import pytest
from test_keep_drafts import _directory, _session
from test_page_budget import _long_history

playwright = pytest.importorskip("playwright.sync_api")

EARLIER = "#comment-list section[data-section=earlier]"
# The pages near the screen are drawn and nothing is on its way.
DRAWN = f"() => document.querySelector('{EARLIER} .citem') && !document.querySelector('{EARLIER} [role=status]:not(.earlier-tail *)')"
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


def _down(page, pages):
    """Scrolls down until so many pages of 50 are listed and those on screen are drawn."""
    for _ in range(200):
        if page.evaluate("() => document.querySelectorAll('.earlier-block').length") >= pages:
            break
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop += 1200; }")
        page.wait_for_timeout(60)
    page.wait_for_timeout(300)


@pytest.mark.parametrize("ipad", [False, True], ids=["desktop-chrome", "ipad-webkit"])
def test_back_to_a_card_far_down_the_list_lands(tmp_path, ipad):
    directory = _directory(tmp_path)
    _long_history(directory, 600)
    with _session(tmp_path, directory, ipad=ipad) as (page, _base, _):
        rail = page.locator("#comment-list")
        toggle = rail.locator('[data-section-toggle="earlier"]')
        toggle.click()
        page.wait_for_function(DRAWN)
        ids = page.evaluate(IDS)
        assert len(ids) == len(set(ids)) >= 50 and int(toggle.locator(".badge").inner_text()) >= 600

        # #40128: left open, it is closed on the next visit; a press brings the first cards again.
        page.reload(wait_until="networkidle")
        assert toggle.get_attribute("aria-expanded") == "false"
        toggle.click()
        page.wait_for_function(DRAWN)
        assert page.evaluate(IDS)[:50] == ids[:50]

        _down(page, 4)
        target = page.evaluate(IDS)[-3]
        frame = page.locator("#content-frame").element_handle().content_frame()
        # As the document's "Back to #N" does; the second time the rail is far from the card.
        for _ in range(2):
            frame.evaluate("id => parent.postMessage({type: 'annotate:back-to-card', commentId: id}, location.origin)", target)
            rail.locator(f'[data-comment-id="{target}"].hl').wait_for()
            where = page.evaluate(LANDED, target)
            assert where["inView"] and where["highlighted"], where
            page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
            page.wait_for_timeout(500)
        assert page.locator(".earlier-block[data-block]").count() >= 1  # pages between were let go


def test_refresh_keeps_the_rail_on_the_same_earlier_card(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 600)
    with _session(tmp_path, directory) as (page, _base, _):
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function(DRAWN)
        _down(page, 3)
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 12000; }")
        page.wait_for_timeout(300)
        before = page.evaluate(TOP)
        page.evaluate("() => AnnotateDocs.reload()")
        page.wait_for_timeout(500)
        page.wait_for_function(DRAWN)
        page.wait_for_timeout(300)
        assert page.evaluate(TOP) == before


def test_previous_card_key_takes_the_rail_to_the_last_earlier_card(tmp_path):
    # PR #243 review: A on a general card redrew the rail, then looked for the
    # card in a block the redraw had emptied; it was highlighted but off screen.
    directory = _directory(tmp_path)
    _long_history(directory, 60)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["general:v0"] = [{
        "id": "last-general", "anchor_id": "general:v0", "version": "v0", "author": "agent:old",
        "status": "addressed_by_agent", "created_at": "2026-01-30T10:00:00Z", "text": "General feedback on v0."}]
    path.write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, _base, _):
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function(DRAWN)
        _down(page, 2)
        assert page.evaluate(IDS)[-1] == "last-general"
        page.evaluate("() => { document.getElementById('drawer-body').scrollTop = 0; }")
        page.wait_for_timeout(300)
        page.keyboard.press("a")  # no card active: Previous goes to the last one
        where = page.evaluate(LANDED, "last-general")
        assert where["inView"] and where["highlighted"], where


def test_refresh_keeps_every_card_on_screen_in_place_on_every_frame(tmp_path):
    # PR #243 review: Refresh made new blocks, which the browser left undrawn for
    # a frame (the cards on screen blinked), and their copied heights drifted.
    directory = _directory(tmp_path)
    _long_history(directory, 600)
    with _session(tmp_path, directory) as (page, _base, _):
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.wait_for_function(DRAWN)
        _down(page, 3)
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
            page.wait_for_function(DRAWN)
            shown.append(page.evaluate(when))
            assert shown[-1] in card.inner_text(), (zone, shown[-1], card.inner_text())
        assert shown[0] != shown[1], shown
