"""7csf: Earlier feedback with thousands of cards opens at once and still reaches every card.

FLD holds 12k earlier cards. Drawing them all at once froze the page 4-10 s, on
every open once the section was left open. Now the section draws its cards in
blocks: those on screen at once, the rest in the background, and the browser
skips laying out blocks off screen. Nothing the reviewer sees changes: the count,
every card in the page (find-in-page), the saved open state, a jump to any card,
however deep, and the rail's place across a Refresh.
"""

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

        # Left open, it opens again on the next visit, with every card in the page.
        page.reload(wait_until="networkidle")
        assert toggle.get_attribute("aria-expanded") == "true"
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
