"""#40128: on a slow line the document's pictures wait while a save or a Send does, and always come back.

Over a page of 26 pictures and a line of 1.3 Mbit/s, 26 to 29 of the 29 to 43 seconds from the press on Send to its receipt
were pictures; the saves and the Send themselves took a tenth of a second.
"""

import json

import pytest
from review_fixtures import complete
from single_page import CHROME, feedback, ready
from test_card_layout import _page, _serve
from test_keep_drafts import _directory, _session
from test_send_small_fix import _open_send

from agent_annotate.categories import publish_plan_revision
from agent_annotate.pagegen import generate

playwright = pytest.importorskip("playwright.sync_api")

from test_pagegen_images import png, write  # noqa: E402

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

NAMES = [f"pic{n}" for n in range(8)]
PICTURE = "[...document.querySelectorAll('.aa img')].find(i => i.alt === '{}')"
ROOM = """() => [document.documentElement.scrollHeight, ...[...document.querySelectorAll('.aa :is(p, img, .aa-img-bar)')].filter(e => e.getClientRects().length).map(e => {
  const r = e.getBoundingClientRect(); return [r.left, r.top + scrollY, r.width, r.height]; }).flat()]"""


def _pictures(tmp_path):
    """The page of the drafts tests with eight pictures, a second question that keeps their section open, and a folded picture."""
    directory = _directory(tmp_path)
    source, text = tmp_path / "review.md", "Build passed on both machines."
    for n, name in enumerate(NAMES):
        size = (390, 844) if n % 2 else (900, 600)  # upright ones have another rule for their size
        write(tmp_path / "shots" / f"{name}.png", png(*size, (20 * n, 90, 200)))
    filler = "\n\n".join(["One more line."] * 8)
    source.write_text(source.read_text().replace(text, text + "\n\n" + "\n\n".join(
        f"![{name}](shots/{name}.png)\n\n{filler}" for name in NAMES)))
    pictures = tmp_path / "pictures"
    generate(source, pictures)
    complete(pictures)
    store = json.loads((directory / "comments.json").read_text())
    question = store["anchors"]["d:q11"][0]
    store["anchors"]["s:checks"] = [{**question, "id": "question-12", "anchor_id": "s:checks", "number": 12}]
    (pictures / "comments.json").write_text(json.dumps(store))
    return pictures


class _Line:
    """A line on which no picture ends and no save is answered, until told."""

    def __init__(self, page):
        self.asked, self.saves, self.held, self.slow = [], [], [], True
        page.route("**/assets/*-pic*.png", self._picture)
        page.route("**/decision*", lambda route: self.saves.append(route))

    def _picture(self, route):
        self.asked.append(next(n for n in NAMES if route.request.url.endswith(f"-{n}.png")))
        if self.slow:
            self.held.append(route)
        else:
            route.continue_()

    def good(self):
        self.slow = False
        for route in self.held:
            try:
                route.continue_()
            except playwright.Error:
                pass  # broken off meanwhile


def _open(page):
    line = _Line(page)
    page.reload(wait_until="domcontentloaded")
    frame = page.locator("#content-frame").element_handle().content_frame()
    frame.wait_for_selector(".aa-img-bar")
    _look(page, frame, "pic0")
    return line, frame


def _look(page, frame, name):
    frame.evaluate(f"{PICTURE.format(name)}.scrollIntoView({{block: 'center'}})")
    page.wait_for_timeout(700)


def _answer(page):
    page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()


def _waiting(frame):
    return set(frame.evaluate("() => [...document.querySelectorAll('.aa img[srcset]')].map(i => i.alt)"))


def _addresses(frame):
    return frame.evaluate("() => [...document.querySelectorAll('.aa img')].map(i => [i.alt, i.src, i.getAttribute('src')])")


@pytest.mark.parametrize("ends, ipad", [("saved", False), ("refused", False), ("never answered", False), ("saved", True)])
def test_pictures_out_of_view_wait_for_a_slow_save_and_come_back(tmp_path, ends, ipad):
    fold = PICTURE.format("pic2") + ".closest('figure').style.display = '{}'"
    with _session(tmp_path, _pictures(tmp_path), ipad=ipad) as (page, _, _):
        page.add_init_script("{ const wait = setTimeout; window.setTimeout = (f, ms, ...a) => wait(f, ms === 60000 ? 7000 : ms, ...a); }")
        line, frame = _open(page)
        assert "pic0" in line.asked and 1 < len(set(line.asked)), line.asked  # some out of view are on their way as well
        frame.evaluate(fold.format("none"))  # as a section that folds when its last question is answered
        addresses = _addresses(frame)
        _answer(page)
        page.wait_for_timeout(500)
        room = pytest.approx(frame.evaluate(ROOM), abs=1)
        assert not _waiting(frame)
        page.wait_for_timeout(900)
        assert line.saves and _waiting(frame) == set(NAMES[1:])  # the one in view goes on
        assert frame.evaluate(ROOM) == room, "something moved"
        assert _addresses(frame) == addresses  # whoever reads a held picture's address gets its own
        # He goes on through the page: nothing more is asked for, and each picture's room stays.
        line.asked.clear()
        _look(page, frame, "pic5")
        assert not line.asked and frame.evaluate(ROOM) == room
        # One he opens large is asked for at once, and only that one.
        frame.locator(".aa-img-bar").nth(NAMES.index("pic5")).locator('[data-aa-scale="50"]').click()
        assert frame.locator(".aa-viewer-frame img").get_attribute("src").endswith("pic5.png")
        page.wait_for_timeout(300)
        assert set(line.asked) == {"pic5"}, line.asked
        frame.locator(".aa-viewer-close").click()
        # One with a preview, whose blank one has the original's size: the original opens. Pressed by script, the viewer
        # reads the picture before the browser has let go of the blank one.
        frame.evaluate(f"() => {{ const i = {PICTURE.format('pic6')}; i.dataset.full = i.getAttribute('src') + '?original'; }}")
        for scale in ("25", "50", "100"):
            frame.locator(".aa-img-bar").nth(NAMES.index("pic6")).locator(f'[data-aa-scale="{scale}"]').evaluate("b => b.click()")
            assert frame.locator(".aa-viewer-frame img").get_attribute("src").endswith("pic6.png?original")
            frame.locator(".aa-viewer-close").click()
        # The browser's own menu asks for the one it is opened on, a copy or a print for all.
        assert "pic3" in _waiting(frame)
        frame.evaluate(f"() => {PICTURE.format('pic3')}.dispatchEvent(new MouseEvent('contextmenu', {{bubbles: true}}))")
        assert _waiting(frame) == set(NAMES[1:]) - {"pic3", "pic5", "pic6"}
        line.good()
        if ends == "saved":
            line.saves[0].continue_()
        elif ends == "refused":
            line.saves[0].fulfill(status=409, content_type="application/json", body='{"error":"not now"}')
        frame.wait_for_function("() => !document.querySelector('.aa img[srcset]')", timeout=6000)
        assert _addresses(frame) == addresses and not frame.locator(".aa img[style*=width]").count()
        frame.evaluate(fold.format(""))
        for name in NAMES:
            _look(page, frame, name)
            frame.wait_for_function(f"() => {{ const i = {PICTURE.format(name)}; return i.currentSrc === i.src && i.naturalWidth === {390 if NAMES.index(name) % 2 else 900}; }}")


def test_a_quick_save_leaves_the_pictures_alone(tmp_path):
    with _session(tmp_path, _pictures(tmp_path)) as (page, _, _):
        _, frame = _open(page)
        page.unroute("**/decision*")
        _answer(page)
        for _ in range(8):
            page.wait_for_timeout(200)
            assert not _waiting(frame)


@pytest.mark.parametrize("event", ["copy", "beforeprint"])
def test_a_copy_or_a_print_brings_the_pictures_back(tmp_path, event):
    with _session(tmp_path, _pictures(tmp_path)) as (page, _, _):
        _, frame = _open(page)
        _answer(page)
        page.wait_for_timeout(1400)
        assert _waiting(frame) == set(NAMES[1:])
        frame.evaluate("event => (event === 'copy' ? document : window).dispatchEvent(new Event(event))", event)
        assert not _waiting(frame)


def test_a_picture_in_a_changed_line_of_a_plan_comes_back(tmp_path):
    """The line is shown with its changed words marked, and put back: with the picture itself, not with a copy of a held one."""
    page_dir = _page(tmp_path)
    write(page_dir / "assets" / "0123456789ab-pic0.png", png(900, 600, (20, 90, 200)))
    line = '<div class="aa"><h1>Alpha</h1><section data-anchor-id="s:one"><h2>One</h2>{}<p>The {} words. <img src="assets/0123456789ab-pic0.png"' \
           ' alt="pic0" loading="lazy" width="900" height="600"></p></section></div>'
    for word in ("first", "second"):
        publish_plan_revision(page_dir, "alpha", line.format("<p>The same line.</p>" * 200, word), title="Alpha")
    process, base = _serve(tmp_path, page_dir)
    try:
        with playwright.sync_playwright() as runner:
            page = runner.chromium.launch(executable_path=str(CHROME), headless=True).new_page()
            page.set_default_timeout(8000)
            page.add_init_script("localStorage.setItem('annotate:plan-changes', 'off')")
            held, previous, saves = [], [], []
            page.route("**/assets/*-pic0.png", lambda route: held.append(route))
            page.route("**/plans/alpha/v1.html", lambda route: previous.append(route))
            page.goto(base + "#view=plans&plan=alpha", wait_until="domcontentloaded")
            frame = page.locator("#content-frame").element_handle().content_frame()
            frame.wait_for_selector("#sp-rev-toggle")
            ready(page)
            feedback(page)
            page.locator("#general-feedback-toggle").click()
            page.locator("#gf-ta").fill("One thought.")
            page.route("**/api/comments?*", lambda route: saves.append(route))
            _open_send(page, 1280)
            page.locator("#round-submit-btn").click()
            frame.wait_for_function("() => document.querySelector('.aa img[srcset]')")
            previous[0].continue_()  # the earlier version comes while the picture waits
            toggle = frame.locator("#sp-rev-toggle")
            frame.wait_for_function("() => document.querySelector('.sp-changed')")
            toggle.evaluate("b => b.click()")  # the page is not free yet
            assert frame.locator("ins.sp-ins").text_content() == "second" and not frame.locator(".aa img").count()
            saves[0].continue_()
            page.wait_for_function("() => !Object.keys(localStorage).some(k => k.startsWith('annotate:saves:'))")
            page.wait_for_timeout(500)
            toggle.evaluate("b => b.click()")
            assert frame.locator(".aa img").count() == 1 and not _waiting(frame)
    finally:
        process.terminate()
        process.wait(timeout=5)
