"""A typed text has an id: a box empties only when the server has that very text, never one with the same words."""
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_small_fix import _poll, _press_send, _store
from test_typed_text_kept import GENERAL, WIDTHS, _count, _old_page, _two

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
# The last release without ids; its tag, or here the commit it was made from.
BEFORE = ("v2.43.7", "8e2b273f")
OLD_FILES = ("shell.js", "typed.js", "app.js", "library.js")  # a tab of that release has all its files from it


def _file_before(name):
    for release in BEFORE:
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
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"] * 2, directory=directory) as (page, directory, _, sends):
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


def _keeps(tab, text):
    _hears(tab)
    assert tab.locator("#gf-ta").input_value() == text and _count(tab) == "1"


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
        send(other, 2)
        assert sent() == sorted([sent_on, "v2"])


@WIDTHS
@pytest.mark.xfail(strict=True, reason="agent-annotate-0gxn: until a box is emptied by its id")
def test_one_text_shown_in_two_tabs_goes_once(tmp_path, monkeypatch, width):
    with _plan(tmp_path, monkeypatch, width) as (page, show, send, sent):
        show(page, "v1")
        page.locator("#gf-ta").fill(GENERAL)
        other = _two(page, width)
        show(other, "v1")
        assert other.locator("#gf-ta").input_value() == GENERAL
        send(page, 1)
        _hears(other)
        assert sent() == ["v1"]
        assert other.locator("#gf-ta").input_value() == "" and _count(other) in ("0", "")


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
