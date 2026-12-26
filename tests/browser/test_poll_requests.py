"""uzd.10: each request a Send, Discard, answer or poll no longer repeats stays gone.

Over Funnel each request in a chain is a round trip Chang waits for, and every
open tab's poll is load on the M1.
"""

import json
from urllib.parse import urlsplit

import pytest
from test_fix_ui_shell import MANUAL_REVIEW_POLL
from test_keep_drafts import _agent, _directory, _loaded, _poll, _session

from agent_annotate.categories import publish_plan_revision

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

POLL_READS = {"/comments.json", "/api/read-state", "/api/categories", "/api/session-monitor", "/current.meta.json"}


def _manual(page):
    page.add_init_script(MANUAL_REVIEW_POLL)  # only _poll polls, so a count is not a timer's
    page.reload(wait_until="networkidle")
    _loaded(page)


def _record(page):
    seen = []
    page.on("request", lambda r: seen.append((r.method, urlsplit(r.url).path, urlsplit(r.url).query)))
    return seen


def _paths(seen, method="GET"):
    return [path for m, path, _ in seen if m == method]


def _at(seen, path):
    return [p for _, p, _ in seen].index(path)


def _answer(page):
    page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
    page.wait_for_timeout(800)  # past the 250 ms counts refresh a read mark used to schedule


def test_an_unchanged_poll_is_one_request_and_a_change_reads_only_what_moved(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        _poll(page)  # the first poll makes every read and remembers them
        seen = _record(page)
        _poll(page, 2)
        assert seen == [("GET", "/api/poll", seen[0][2])] * 2, seen
        seen.clear()
        _agent(base, "api/comments/batch", {"items": [{"anchor_id": "s:checks", "text": "New card.", "version": "v1"}]})
        _poll(page)
        reads = _paths(seen)
        assert reads[0] == "/api/poll" and "/comments.json" in reads and "/api/session-monitor" not in reads, reads


def test_an_older_server_without_the_one_poll_gets_every_read(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        page.route("**/api/poll?*", lambda route: route.fulfill(status=404, content_type="application/json", body="{}"))
        _poll(page)
        seen = _record(page)
        _poll(page)  # asks once, gets a 404, and reads as before
        assert _paths(seen).count("/api/poll") == 1 and POLL_READS <= set(_paths(seen)), seen
        seen.clear()
        _poll(page)  # and does not ask that server again
        assert "/api/poll" not in _paths(seen) and POLL_READS <= set(_paths(seen)), seen


def test_an_answer_takes_the_counts_from_its_read_mark(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        seen = _record(page)
        _answer(page)
        marks = [n for n, (m, path, _) in enumerate(seen) if (m, path) == ("POST", "/api/read-state")]
        assert marks and "counts=1" in seen[marks[-1]][2], seen
        assert "/api/categories" not in _paths(seen[marks[0]:]), seen


def test_a_send_with_no_draft_reads_the_store_once_before_it_submits(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        _answer(page)
        seen = _record(page)
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        expect(page.locator("#round-confirm-backdrop")).to_be_hidden()
        assert _paths(seen[:_at(seen, "/api/rounds/submit")]).count("/comments.json") == 1, seen


def test_a_discard_reads_the_page_back_once(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        _answer(page)
        page.locator("#send-btn").click()
        seen = _record(page)
        page.locator("#round-discard-btn").click()
        expect(page.locator("#round-confirm-backdrop")).to_be_hidden()
        page.wait_for_timeout(500)
        assert _paths(seen[_at(seen, "/api/rounds/discard"):]).count("/comments.json") == 1, seen


def _pending(page):
    return page.evaluate("() => AnnotateDocs.pageRoundPending()")


def _unread(page):
    return page.evaluate("() => AnnotateDocs.categories().categories.find(c => c.id === 'review').counts.unread")


@pytest.mark.parametrize("action, fails", [("submit", 1), ("discard", 1), ("submit", 2)])
def test_a_failed_read_back_after_a_send_or_discard_is_read_again(tmp_path, action, fails):
    # Review of b82ca42: the tab showed the cleared verdict as pending after one 500. Review of
    # eeb804b: after two, the retry failed too, and the next healthy poll must show the store.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        _answer(page)
        assert _pending(page) == 1
        posted, fault = [], []
        page.on("response", lambda r: posted.append(1) if urlsplit(r.url).path == f"/api/rounds/{action}" and r.ok else None)

        def read_back(route):
            if posted and len(fault) < fails:
                fault.append(route.request.url)
                route.fulfill(status=500, content_type="application/json", body='{"error":"transient"}')
            else:
                route.continue_()

        page.route("**/comments.json?*", read_back)
        page.locator("#send-btn").click()
        page.locator(f"#round-{action}-btn").click()
        expect(page.locator("#round-confirm-backdrop")).to_be_hidden()
        page.wait_for_timeout(350)
        assert posted and len(fault) == fails
        second = page.context.new_page()
        second.goto(base + "#view=review", wait_until="networkidle")
        _loaded(second)
        assert _pending(second) == 0, "the server cleared it"
        page.bring_to_front()
        _poll(page)
        assert _pending(page) == 0


def test_a_read_mark_overtaken_by_a_counts_read_still_shows_its_counts(tmp_path):
    # Review of b82ca42: a categories GET asked after the mark but sampled before it kept the old count.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        before = _unread(page)
        assert before > 0
        page.evaluate("""() => {
            const original = window.fetch;
            window.fetch = (resource, options) => {
                if (options?.method === 'POST' && String(resource).includes('/api/read-state')) {
                    return new Promise((resolve, reject) => {
                        window.releaseMark = () => original(resource, options).then(resolve, reject);
                    });
                }
                return original(resource, options);
            };
            window.pendingMark = AnnotateDocs.markRead([AnnotateDocs.findComment('question-11')]);
        }""")
        page.wait_for_function("() => !!window.releaseMark")
        page.evaluate("() => AnnotateDocs.refreshStore()")
        assert _unread(page) == before
        page.evaluate("async () => { window.releaseMark(); await window.pendingMark; }")
        server = next(c["counts"]["unread"] for c in page.request.get(base + "api/categories").json()["categories"] if c["id"] == "review")
        assert server == before - 1
        page.wait_for_function("n => AnnotateDocs.categories().categories.find(c => c.id === 'review').counts.unread === n", arg=server)


HOLD_ONE_GET = """path => {
    const real = window.fetch;
    let hold = true;
    window.fetch = (resource, options) => {
        if (hold && new URL(resource, location.href).pathname === path && (!options?.method || options.method === 'GET')) {
            hold = false;
            return real(resource, options).then(answer => new Promise(resolve => {
                window.oldStatus = answer.status;
                window.releaseOld = () => resolve(answer);
            }));
        }
        return real(resource, options);
    };
}"""


@pytest.mark.parametrize("held, action", [("/comments.json", "discard"), ("/api/poll", "discard"), ("/api/poll", "submit")],
                         ids=["legacy-discard", "batch-discard", "batch-send"])
def test_a_poll_asked_before_a_failed_read_back_cannot_clear_its_recovery(tmp_path, held, action):
    # Review of 02d2881: a poll asked before the Send or Discard and answered after it cleared the stale mark.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        if held == "/comments.json":
            page.route("**/api/poll?*", lambda route: route.fulfill(status=404, body="{}"))
        _answer(page)
        assert _pending(page) == 1
        _poll(page, 2)  # the poll's ETags are known, or the tab is back on the old reads
        page.evaluate(HOLD_ONE_GET, held)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("() => !!window.releaseOld")
        assert page.evaluate("window.oldStatus") in (200, 304)
        posted, fault = [], []
        page.on("response", lambda r: posted.append(1) if urlsplit(r.url).path == f"/api/rounds/{action}" and r.ok else None)

        def read_back(route):
            if posted and len(fault) < 2:
                fault.append(route.request.url)
                route.fulfill(status=500, content_type="application/json", body='{"error":"transient"}')
            else:
                route.continue_()

        page.route("**/comments.json?*", read_back)
        page.locator("#send-btn").click()
        page.locator(f"#round-{action}-btn").click()
        expect(page.locator("#round-confirm-backdrop")).to_be_hidden()
        page.wait_for_timeout(350)
        # em5q: a Send's own answer shows its cards sent at once; a Discard's still waits for a read.
        shown = 0 if action == "submit" else 1
        assert posted and len(fault) == 2 and _pending(page) == shown
        page.evaluate("() => window.releaseOld()")
        page.wait_for_timeout(350)
        assert _pending(page) == shown  # the older poll landing changes nothing
        with page.expect_response(lambda r: urlsplit(r.url).path == "/comments.json" and r.status in (200, 304), timeout=4500):
            _poll(page)
        assert _pending(page) == 0


@pytest.mark.parametrize("lands", ["after", "before"])
def test_a_poll_asked_after_the_action_clears_the_recovery_when_its_read_back_fails(tmp_path, lands):
    # Review of 50eaf26: the mark was taken when the read-back failed, after this poll had its number.
    # It may land after the failure, or before it while the read-back is still settling.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        _answer(page)
        _poll(page, 2)
        posted, first, faults, passing = [], [], [], []
        page.on("response", lambda r: posted.append(1) if urlsplit(r.url).path == "/api/rounds/discard" and r.ok else None)

        def read_back(route):
            if not posted or passing or len(faults) >= 2:
                route.continue_()
            elif not first:
                first.append(route)  # held until the poll below is asked
            else:
                faults.append(route.request.url)
                route.fulfill(status=500, content_type="application/json", body='{"error":"transient"}')

        page.route("**/comments.json?*", read_back)
        page.locator("#send-btn").click()
        page.locator("#round-discard-btn").click()
        for _ in range(40):
            if first:
                break
            page.wait_for_timeout(100)
        assert posted and first
        page.evaluate(HOLD_ONE_GET, "/api/poll")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("() => !!window.releaseOld")
        fresh = lambda r: urlsplit(r.url).path == "/comments.json" and r.status == 200  # noqa: E731
        if lands == "before":
            passing.append(1)
            with page.expect_response(fresh, timeout=4500):
                page.evaluate("() => window.releaseOld()")
            passing.clear()
            page.wait_for_timeout(200)
        faults.append(first[0].request.url)
        first[0].fulfill(status=500, content_type="application/json", body='{"error":"transient"}')
        expect(page.locator("#round-confirm-backdrop")).to_be_hidden()
        page.wait_for_timeout(350)
        assert len(faults) == 2
        if lands == "after":
            assert _pending(page) == 1
            with page.expect_response(fresh, timeout=4500):
                page.evaluate("() => window.releaseOld()")
            page.wait_for_timeout(350)
        assert _pending(page) == 0  # this poll, not one more


def test_the_plans_stay_on_the_page_when_the_counts_come_without_them(tmp_path):
    # #40128: the list of plans came with each count and each read mark, 66 kB a time on a large page.
    directory = _directory(tmp_path)
    publish_plan_revision(directory, "first", "<html><body>One</body></html>", title="First plan")
    shown = "() => [AnnotateDocs.plans().map(p => p.id), (AnnotateDocs.categories().plan_topics || []).length > 0]"
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        _poll(page)
        bodies, old = [], []
        page.on("response", lambda r: bodies.append(r.json()) if urlsplit(r.url).path in ("/api/read-state", "/api/categories")
                and r.status == 200 and "categories" in r.text() else None)
        _answer(page)  # its read mark brings the counts
        assert bodies and not any("plans" in b for b in bodies), bodies
        assert page.evaluate(shown) == [["first"], True]
        # A plan that is new comes with the next poll, and stays when the counts come without it again.
        publish_plan_revision(directory, "second", "<html><body>Two</body></html>", title="Second plan")
        for _ in range(3):
            _poll(page)
            assert page.evaluate(shown) == [["first", "second"], True]
        # An older server, put back while the page is open, knows no mark: it sends them all, and is not asked with one again.
        def older(route):
            old.append(urlsplit(route.request.url).query)
            whole = route.fetch(url=base + "api/categories", headers={**route.request.headers, "if-none-match": ""}).json()
            whole.pop("plans_mark")
            route.fulfill(status=200, content_type="application/json", body=json.dumps(whole))
        page.route("**/api/categories*", older)
        page.route("**/api/poll?*", lambda route: route.fulfill(status=404, content_type="application/json", body="{}"))
        _poll(page, 2)
        assert old[0].startswith("plans=") and old[1:] and not any(old[1:]), old
        assert page.evaluate(shown) == [["first", "second"], True]


def test_a_tab_reads_the_marks_again_only_when_another_one_marked_something(tmp_path):
    # #40128: each answer brought all 2,500 read marks of a large page again with the next poll, 38 kB.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        _poll(page, 2)
        seen = _record(page)
        state = "() => AnnotateDocs.readStateOf(AnnotateDocs.findComment('question-11'))"
        assert page.evaluate(state) == "unread"
        _answer(page)
        _poll(page, 2)
        assert page.evaluate(state) == "read" and ("POST", "/api/read-state") in [s[:2] for s in seen]
        assert "/api/read-state" not in _paths(seen), seen
        other = page.context.new_page()
        other.goto(base + "#view=review", wait_until="networkidle")
        _loaded(other)
        assert other.evaluate(state) == "read"  # what the server has
        assert other.evaluate("async () => { const c = AnnotateDocs.findComment('reply-card'); const r = await AnnotateDocs.markRead([c]); return !r || r.ok; }")
        page.bring_to_front()
        _poll(page, 2)
        assert _paths(seen).count("/api/read-state") == 1, seen
        assert page.evaluate("() => AnnotateDocs.readStateOf(AnnotateDocs.findComment('reply-card'))") == "read" == page.evaluate(state)


def test_a_mark_that_overtakes_a_slow_read_of_the_marks_is_not_lost(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        _poll(page, 2)
        # Another computer marked a card: the poll reads the marks, and its answer from before the tab's own mark lands after it was made.
        page.request.post(base + "api/read-state", data={"items": [{"id": "reply-card", "sig": "other"}]})
        page.evaluate(HOLD_ONE_GET, "/api/read-state")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("() => !!window.releaseOld")
        page.evaluate("""() => { const real = window.fetch; window.fetch = (url, o) => o?.method === 'POST' && String(url).includes('/api/read-state')
            ? real(url, o).then(answer => new Promise(go => { window.releaseMark = () => go(answer); })) : real(url, o);
            window.marked = AnnotateDocs.markRead([AnnotateDocs.findComment('question-11')]); }""")
        page.wait_for_function("() => !!window.releaseMark")
        page.evaluate("() => window.releaseOld()")
        page.wait_for_timeout(400)
        page.evaluate("async () => { window.releaseMark(); await window.marked; }")
        _poll(page, 2)
        assert page.evaluate("() => AnnotateDocs.readStateOf(AnnotateDocs.findComment('question-11'))") == "read"


def test_a_mark_that_never_arrived_does_not_stay_read_here_because_another_one_did(tmp_path):
    # Review 36: the answer to the first mark gave the list its new name, though the list here also held the second.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        _poll(page, 2)
        state = "id => AnnotateDocs.readStateOf(AnnotateDocs.findComment(id))"
        page.evaluate("""() => { const real = window.fetch; let n = 0; window.fetch = (url, o) => {
            if (o?.method !== 'POST' || !String(url).includes('/api/read-state')) return real(url, o);
            return ++n === 2 ? Promise.reject(new TypeError('lost')) : real(url, o).then(answer => new Promise(go => { window.releaseMark = () => go(answer); })); };
          window.first = AnnotateDocs.markRead([AnnotateDocs.findComment('question-11')]);
          window.second = AnnotateDocs.markRead([AnnotateDocs.findComment('reply-card')]); }""")
        page.wait_for_function("() => !!window.releaseMark")
        page.evaluate("async () => { await window.second; window.releaseMark(); await window.first; }")
        assert page.evaluate(state, "reply-card") == "read"
        _poll(page, 2)
        assert [page.evaluate(state, "question-11"), page.evaluate(state, "reply-card")] == ["read", "unread"]
        # From now on this tab reads them all after each mark, as before the shortcut.
        seen = _record(page)
        page.evaluate("""async () => { const done = AnnotateDocs.markRead([AnnotateDocs.findComment('reply-card')]);
          while (!window.releaseMark) await new Promise(r => setTimeout(r, 20)); await new Promise(r => setTimeout(r, 300)); window.releaseMark(); await done; }""")
        _poll(page, 2)
        assert page.evaluate(state, "reply-card") == "read" and "/api/read-state" in _paths(seen), seen


def test_a_mark_that_fails_after_another_one_arrived_is_unread_again_with_the_next_check(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, _, _):
        _manual(page)
        _poll(page, 2)
        page.evaluate("""async () => { const real = window.fetch; window.fetch = (url, o) => o?.method === 'POST' && o.body?.includes?.('lost')
            ? Promise.reject(new TypeError('lost')) : real(url, o);
          for (const id of ['fine', 'lost']) await AnnotateDocs.markReadItems([{ id, sig: 'x' }]); }""")
        held = "() => ['lost', 'fine'].filter(id => AnnotateDocs.readRecord(id))"
        assert page.evaluate(held) == ["lost", "fine"]
        _poll(page)
        assert page.evaluate(held) == ["fine"]


def test_two_marks_that_fail_around_a_whole_read_leave_nothing_read_that_the_server_does_not_have(tmp_path):
    # Review 36, second look: the first one failed last, and its failure hid the other's.
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        _manual(page)
        _poll(page, 2)
        page.evaluate("""() => { const real = window.fetch; window.fetch = (url, o) => {
            if (o?.method !== 'POST' || !String(url).includes('/api/read-state')) return real(url, o);
            if (o.body.includes('late')) return new Promise((_, no) => { window.failLate = () => no(new TypeError('lost')); });
            return o.body.includes('lost') ? Promise.reject(new TypeError('lost')) : real(url, o); };
          window.mark = id => AnnotateDocs.markReadItems([{ id, sig: 'x' }]);
          window.late = mark('late'); }""")
        held = "() => ['late', 'lost', 'fine', 'other'].filter(id => AnnotateDocs.readRecord(id))"
        page.request.post(base + "api/read-state", data={"items": [{"id": "other", "sig": "x"}]})
        _poll(page, 2)
        assert page.evaluate(held) == ["other"]  # the whole read, without the one still on its way
        page.evaluate("async () => { await mark('lost'); window.failLate(); await window.late; await mark('fine'); }")
        assert page.evaluate(held) == ["lost", "fine", "other"]
        _poll(page, 2)
        assert page.evaluate(held) == ["fine", "other"]
