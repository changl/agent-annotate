"""#40128: on a slow line the document's pictures wait while a save or a Send does, and always come back.

Over a page of 26 pictures and a line of 1.3 Mbit/s, 26 to 29 of the 29 to 43 seconds from the press on Send to its receipt
were pictures; the saves and the Send themselves took a tenth of a second.
"""

import json

import pytest
from review_fixtures import complete
from test_keep_drafts import _directory, _session

from agent_annotate.pagegen import generate

playwright = pytest.importorskip("playwright.sync_api")

from single_page import CHROME  # noqa: E402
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
    return set(frame.evaluate("() => [...document.querySelectorAll('.aa img')].filter(i => i.src.startsWith('data:')).map(i => i.alt)"))


@pytest.mark.parametrize("ends, ipad", [("saved", False), ("refused", False), ("never answered", False), ("saved", True)])
def test_pictures_out_of_view_wait_for_a_slow_save_and_come_back(tmp_path, ends, ipad):
    fold = PICTURE.format("pic2") + ".closest('figure').style.display = '{}'"
    with _session(tmp_path, _pictures(tmp_path), ipad=ipad) as (page, _, _):
        page.add_init_script("{ const wait = setTimeout; window.setTimeout = (f, ms, ...a) => wait(f, ms === 60000 ? 7000 : ms, ...a); }")
        line, frame = _open(page)
        assert "pic0" in line.asked and 1 < len(set(line.asked)), line.asked  # some out of view are on their way as well
        frame.evaluate(fold.format("none"))  # as a section that folds when its last question is answered
        _answer(page)
        page.wait_for_timeout(500)
        room = pytest.approx(frame.evaluate(ROOM), abs=1)
        assert not _waiting(frame)
        page.wait_for_timeout(900)
        assert line.saves and _waiting(frame) == set(NAMES[1:])  # the one in view goes on
        assert frame.evaluate(ROOM) == room, "something moved"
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
        line.good()
        if ends == "saved":
            line.saves[0].continue_()
        elif ends == "refused":
            line.saves[0].fulfill(status=409, content_type="application/json", body='{"error":"not now"}')
        frame.wait_for_function(f"() => {PICTURE.format('pic6')}.src.startsWith('http')", timeout=6000)
        assert not _waiting(frame) and not frame.locator(".aa img[style*=width]").count()
        frame.evaluate(fold.format(""))
        for name in NAMES:
            _look(page, frame, name)
            frame.wait_for_function(f"() => {PICTURE.format(name)}.naturalWidth === {390 if NAMES.index(name) % 2 else 900}")


def test_a_quick_save_leaves_the_pictures_alone(tmp_path):
    with _session(tmp_path, _pictures(tmp_path)) as (page, _, _):
        _, frame = _open(page)
        page.unroute("**/decision*")
        _answer(page)
        for _ in range(8):
            page.wait_for_timeout(200)
            assert not _waiting(frame)
