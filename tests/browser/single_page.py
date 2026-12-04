"""Navigation helpers for the accepted shell; no product behavior is stubbed."""

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest

playwright = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/, for scripts that import this file
from browser_pick import SYSTEM_CHROME, pick_browser  # noqa: E402

CHROME = pick_browser() or SYSTEM_CHROME  # Google Chrome only when no headless shell is installed at all


def ready(page):
    # A route change loads data like a page load does, so it gets the same 15 s as page.goto.
    page.locator('body[data-ready="1"]').wait_for(state="attached", timeout=15000)


def go(page, view="review", **params):
    # The shell sets this completion flag at the end of every async route,
    # but leaves the previous value in place while a new route is loading.
    # Clear only the inert readiness marker, then await the shell setting it.
    page.evaluate("p => {document.body.dataset.ready='0'; window.AA.go(p)}", {"view": view, **params})
    ready(page)
    playwright.expect(page.locator("body")).to_have_attribute("data-view", view)
    page.wait_for_function(
        "view => document.querySelector('#aa-tabs [aria-current=page]')?.dataset.view === view", arg=view
    )


def feedback(page):
    page.evaluate("() => window.AA.rail.reveal()")


def history(page):
    feedback(page)
    page.locator("#tab-history").click()
    page.locator("#history-body").wait_for(state="visible")


def project_notes(page):
    """mme: the agent's progress notes sit in one folded row under the versions."""
    fold = page.locator("#project-panel-review > details.project-notes")
    if fold.get_attribute("open") is None:
        fold.locator("> summary").click()


# A round sent, nested under the version it was sent on (yvj).
ROUNDS = "#history-body .vact-block:not(.vact-agent)"


def sent(page):
    # Each version opens to what was sent and done on it; open every one shown.
    page.locator("#history-body .vrow-toggle:visible").first.wait_for()
    for toggle in page.locator('#history-body .vrow-toggle[aria-expanded="false"]:visible').all():
        toggle.click()


def section(page, key, root="#comment-list"):
    feedback(page)
    head = page.locator(f'{root} [data-section-toggle="{key}"], {root} [data-sec-toggle="{key}"]')
    head.wait_for(state="visible")
    if head.get_attribute("aria-expanded") != "true":
        head.click()
    return page.locator(f'{root} .sec[data-section="{key}"]')


@contextmanager
def browser_page(tmp_path, directory, width=1440, height=960, ipad=False):
    from test_card_layout import _serve

    process, base = _serve(tmp_path, directory)
    registry = tmp_path / "state" / "bus.json"
    if registry.exists():
        data = json.loads(registry.read_text())
        record = data["slugs"]["items-model"]
        record.update(port=urlsplit(base).port, url=base)
        registry.write_text(json.dumps(data))
    try:
        with playwright.sync_playwright() as runner:
            if ipad:
                try:
                    browser = runner.webkit.launch()
                except playwright.Error:
                    pytest.skip("Playwright WebKit is not installed")
                device = ipad if isinstance(ipad, str) else "iPad Pro 11 landscape"
                page = browser.new_context(**runner.devices[device]).new_page()
            else:
                browser = runner.chromium.launch(executable_path=str(CHROME), headless=True)
                page = browser.new_page(viewport={"width": width, "height": height})
            page.set_default_timeout(5000)
            page.set_default_navigation_timeout(15_000)
            page.goto(base + "#view=review", wait_until="networkidle")
            ready(page)
            try:
                yield page, base
            finally:
                page.unroute_all(behavior="wait")
                browser.close()
    finally:
        process.terminate()
        process.wait(timeout=5)
