"""#40128: on a page with many versions, a visit and the regular check read their names only; History reads the whole list."""

import json
import re

import pytest
from test_keep_drafts import _directory, _loaded, _poll, _session
from test_poll_requests import _manual, _record

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

SHORT = re.compile(r"/current\.meta\.json\?view=page$")
WHOLE = re.compile(r"/current\.meta\.json$")


def _entry(n):
    return {"version": f"old{n}", "ts": f"2026-08-{n % 28 + 1:02d}T{n % 24:02d}:00:00Z", "label": f"Label {n}"}


def _many(directory, n=40):
    path = directory / "current.meta.json"
    meta = json.loads(path.read_text())
    meta["history"] = [_entry(i) for i in range(n)] + meta["history"]
    meta["content_stamps"] = {**meta.get("content_stamps", {}), **{f"old{i}": {"whole": f"hash-{i}"} for i in range(n)}}
    path.write_text(json.dumps(meta))
    return path


def _page(tmp_path):
    directory = _directory(tmp_path)
    return directory, _many(directory)


def _reads(seen):
    return ["short" if query else "whole" for _, path, query in seen if path == "/current.meta.json"]


def _open(page):
    page.locator("#tab-history").click()


def _rows(page):
    return page.locator("#vrail-body-review .vrow")


def _close(page):
    page.locator("#tab-feedback").click()


def test_only_an_open_history_reads_the_whole_list_of_versions(tmp_path):
    directory, path = _page(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        seen = _record(page)
        _manual(page)
        _poll(page)
        assert _reads(seen) and set(_reads(seen)) == {"short"}, _reads(seen)
        seen.clear()
        _poll(page, 2)  # nothing new: not read again
        assert _reads(seen) == [], seen
        seen.clear()
        _open(page)
        expect(_rows(page)).to_have_count(20)
        expect(_rows(page).nth(5)).to_contain_text("Label ")
        expect(_rows(page).nth(5).locator(".vrow-time")).not_to_be_empty()
        assert _reads(seen) == ["whole"], _reads(seen)
        # Opened again, nothing published since: drawn at once, and asked once whether it is still the same.
        _close(page)
        _poll(page)
        page.evaluate("""() => { window.notes = 0; new MutationObserver(() => {
          if (document.querySelector('#vrail-body-review .vrail-empty')) window.notes++; }).observe(document.body, { childList: true, subtree: true }); }""")
        seen.clear()
        with page.expect_response(WHOLE) as again:
            _open(page)
        expect(_rows(page)).to_have_count(20)
        assert again.value.status == 304 and _reads(seen) == ["whole"] and page.evaluate("() => window.notes") == 0, _reads(seen)
        # A version published while it is closed is there at the next opening; one while it is open, at the next check.
        for name, is_open in (("newer", False), ("newest", True)):
            (_open if is_open else _close)(page)
            meta = json.loads(path.read_text())
            meta["history"].append({"version": name, "ts": "2026-12-20T10:00:00Z", "label": f"The {name} one"})
            path.write_text(json.dumps(meta))
            _poll(page)
            _open(page)
            expect(_rows(page).first).to_contain_text(f"The {name} one")


def test_history_is_the_same_as_with_the_whole_list_from_the_start(tmp_path):
    directory, _ = _page(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        def drawn():
            _open(page)
            expect(_rows(page)).to_have_count(20)
            page.wait_for_load_state("networkidle")
            page.locator("#vrail-body-review .vrail-more").click()
            expect(_rows(page)).to_have_count(40)
            return page.locator("#history-body").inner_text(), page.locator("#aa-fresh").get_attribute("title")

        now = drawn()
        page.route(SHORT, lambda route: route.continue_(url=route.request.url.replace("?view=page", "")))
        page.reload(wait_until="networkidle")
        _loaded(page)
        assert drawn() == now


def test_a_list_that_cannot_be_read_says_so_and_comes_with_the_next_check(tmp_path):
    directory, _ = _page(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        page.route(WHOLE, lambda route: route.abort())
        _open(page)
        note = page.locator("#vrail-body-review .vrail-empty")
        expect(note).to_have_text("The versions could not be loaded. Trying again…")
        expect(_rows(page)).to_have_count(0)
        page.unroute(WHOLE)
        _poll(page)
        expect(_rows(page)).to_have_count(20)
        expect(note).to_have_count(0)


@pytest.mark.parametrize("while_open", [False, True], ids=["closed", "open"])
def test_new_content_in_a_visited_version_shows_also_in_another_tab(tmp_path, while_open):
    # Review 36: only the version's content stamp changes, after the whole list was read.
    directory, path = _page(tmp_path)
    store = json.loads((directory / "comments.json").read_text())
    card = next(c for cards in store["anchors"].values() for c in cards if c["id"] == "question-11")
    store["anchors"]["copy:item1"] = [{**card, "id": "library-1", "number": 301, "category": "library", "anchor_id": "copy:item1"}]
    (directory / "comments.json").write_text(json.dumps(store))  # so the page has a Library
    with _session(tmp_path, directory) as (page, _, _):
        assert page.evaluate("async () => (await fetch('./api/seen?author=' + encodeURIComponent(AnnotateDocs.identity().email), { method: 'POST',"
                             " headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ version: 'old35' }) })).ok")
        _manual(page)
        badge = page.locator('#vrail-body-review .vrow[data-version="old35"] .vrow-new')
        _open(page)
        expect(_rows(page)).to_have_count(20)
        expect(badge).to_have_count(0)

        def change():
            meta = json.loads(path.read_text())
            meta["content_stamps"]["old35"] = {"whole": "another"}
            path.write_text(json.dumps(meta))

        if not while_open:
            _close(page)
            _poll(page)
            change()
            _poll(page)
            held = []
            page.route(WHOLE, lambda route: route.continue_() if held else held.append(route))
        page.evaluate("() => window.AA.go({ view: 'library', history: 'all' })")
        page.wait_for_function("() => window.AA.view === 'library' && AnnotateDocs.viewDoc() === null")
        _open(page)
        if not while_open:  # the check before said that the list is another: the old one is not shown meanwhile
            expect(page.locator("#vrail-body-review .vrail-empty")).to_have_text("Loading the versions…")
            expect(_rows(page)).to_have_count(0)
            page.wait_for_timeout(200)
            held[0].continue_()
        expect(_rows(page)).to_have_count(20)
        if while_open:
            _poll(page)
            change()
            seen = _record(page)
            _poll(page)
        expect(badge).to_have_count(1)
        if while_open:
            assert "/api/history" not in [p for _, p, _ in seen], seen  # the Sends are not read again for it
            seen.clear()
            _poll(page)
            assert _reads(seen) == [], seen


def test_a_late_short_answer_does_not_replace_a_newer_whole_list(tmp_path):
    directory, path = _page(tmp_path)

    def publish(name):
        meta = json.loads(path.read_text())
        meta["history"].append({"version": name, "ts": "2026-12-20T10:00:00Z", "label": f"The {name} one"})
        path.write_text(json.dumps(meta))

    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        _poll(page)
        publish("first")
        held = []
        page.route(SHORT, lambda route: held.append((route, route.fetch())))
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        for _ in range(50):
            if held:
                break
            page.wait_for_timeout(100)
        publish("second")
        _open(page)
        expect(_rows(page).first).to_contain_text("The second one")
        _rows(page).first.focus()
        route, answer = held[0]
        route.fulfill(response=answer)
        page.wait_for_timeout(600)
        expect(_rows(page).first).to_contain_text("The second one")
        expect(_rows(page).first).to_be_focused()


def test_where_a_send_got_to_follows_the_last_answer_also_after_history_was_open(tmp_path):
    # The same short answer before and after: it must count again, not the whole one read in between.
    directory, _ = _page(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        def answer(state):
            def handle(route):
                if route.request.headers.get("if-none-match") == f'"{state}"':
                    return route.fulfill(status=304, headers={"ETag": f'"{state}"'})
                data = route.fetch(headers={k: v for k, v in route.request.headers.items() if k != "if-none-match"}).json()
                data["delivery_status"] = {"deliveries": [{"id": "one", "delivered": state == "sent"}]}
                return route.fulfill(json=data, headers={"ETag": f'"{state}"'})
            return handle

        label = "() => AnnotateDocs.deliveryLabel('one')"
        page.route("**/api/poll?*", lambda route: route.fulfill(status=404, content_type="application/json", body="{}"))
        page.route(SHORT, answer("sent"))
        page.route(WHOLE, answer("waiting"))
        _manual(page)
        _poll(page)
        assert page.evaluate(label) == "Sent"
        _open(page)
        expect(_rows(page)).to_have_count(20)
        assert page.evaluate(label) == "Waiting for the agent"
        _close(page)
        _poll(page)
        assert page.evaluate(label) == "Sent"
