"""uzd: on a long page the first load and a Send each move under a tenth of the comment store.

Chang (card 251): a Send carried thousands of old history items and comments the
review page does not show. Settled feedback from older versions loads when the
reviewer opens it (test_page_store); a Send carries only this round.
"""

import gzip
import json
import urllib.request
from urllib.parse import parse_qs, urlsplit

import pytest
from test_fix_ui_shell import MANUAL_REVIEW_POLL, _reissued_card, _stage_review
from test_keep_drafts import _agent, _directory, _loaded, _session

from agent_annotate import store as page_storage
from agent_annotate.categories import publish_plan_revision
from agent_annotate.review_versions import activate

playwright = pytest.importorskip("playwright.sync_api")

# Every byte the top frame read since `since` (304s count as nothing: they carry no body).
BYTES = """(since) => performance.getEntriesByType('resource').slice(since)
  .map(e => [e.name.replace(location.origin, ''), e.decodedBodySize])"""


def _long_history(directory, n=1500):
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    done = {"verdict": "accept", "by": "reviewer@example.com", "ts": "2026-09-01T10:00:00Z"}
    for i in range(n):
        aid = f"s:old{i}"
        area = "archived" if i % 2 else "anchors"
        store[area][aid] = [{
            "id": f"old-{i}", "anchor_id": aid, "version": "v0", "author": "agent:old",
            "status": "archived" if i % 2 else "addressed_by_agent", "created_at": "2026-09-01T09:00:00Z",
            "text": "Settled long ago. " * 20, "decision": done,
            "decision_request": {"prompt": f"Old question {i}?", "options": [{"id": "accept", "label": "Yes"}]},
            "replies": [{"author": "reviewer@example.com", "text": "Answered. " * 15, "ts": "2026-09-01T10:00:00Z", "sent_at": "2026-09-01T10:00:00Z"}]}]
    path.write_text(json.dumps(store))
    meta_path = directory / "current.meta.json"
    meta = json.loads(meta_path.read_text())
    meta["history"] = [{"version": "v0"}] + meta.get("history", [])  # an older published version
    meta_path.write_text(json.dumps(meta))


def test_first_load_and_send_stay_under_a_tenth_of_the_store(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory)
    with _session(tmp_path, directory) as (page, base, _):
        with urllib.request.urlopen(base + "comments.json?view=poll") as response:
            full = len(response.read())
        assert full > 1_000_000
        page.wait_for_load_state("networkidle")
        first = page.evaluate(BYTES, 0)
        store = [(url, size) for url, size in first if "comments.json" in url]
        assert store and all(url.endswith("view=page") for url, _ in store), store
        assert sum(size for _, size in store) * 10 < full, store

        posts = []
        page.on("request", lambda r: r.method != "GET" and posts.append(len(r.post_data or "")))
        since = len(page.evaluate(BYTES, 0))
        page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
        page.locator("#send-btn").click()
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !document.querySelector('#round-confirm-backdrop.vis')")
        page.wait_for_load_state("networkidle")
        send = page.evaluate(BYTES, since)
        assert not any("view=poll" in url for url, _ in send), send
        assert sum(size for _, size in send) * 10 < full, send
        assert posts and sum(posts) < 4096, posts


FIRST_READS = ("current.meta.json?view=page", "comments.json?view=page", "api/categories", "api/project")


def test_first_screen_reads_leave_before_the_scripts_and_only_once(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (first, base, _):
        page = first.context.new_page()
        requests = []
        page.on("request", lambda r: requests.append(r.url.replace(base, "")))

        def slow_script(route):
            page.wait_for_timeout(400)  # a slow network or a busy server
            route.continue_()

        page.route("**/shell.js", slow_script)
        page.goto(base + "#view=review", wait_until="networkidle")
        page.locator("#comment-list .citem").first.wait_for()
        for read in FIRST_READS:
            assert requests.count(read) == 1, (read, requests)
        start = page.evaluate("""(reads) => {
          const entries = performance.getEntriesByType('resource');
          const shell = entries.find(e => e.name.endsWith('/shell.js'));
          return reads.map(r => entries.find(e => e.name.endsWith('/' + r)).startTime - shell.responseEnd);
        }""", list(FIRST_READS))
        assert all(gap < 0 for gap in start), start


def test_scripts_arriving_after_the_head_reads_time_out_still_show_the_cards(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (first, base, _):
        page = first.context.new_page()
        # The head's 10 s timeout, shortened: its four reads get 600 ms, every later read keeps its own.
        page.add_init_script("""(() => { const timeout = AbortSignal.timeout.bind(AbortSignal); let head = 4;
          AbortSignal.timeout = ms => timeout(head-- > 0 ? 600 : ms); })()""")

        def late_script(route):
            page.wait_for_timeout(1500)  # past the head reads' timeout
            route.continue_()

        page.route("**/shell.js", late_script)
        page.goto(base + "#view=review")
        page.locator("#comment-list .citem").first.wait_for(timeout=10000)


def test_a_private_review_link_reads_after_its_session(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (first, base, _):
        page = first.context.new_page()
        requests = []
        page.on("request", lambda r: requests.append(r.url.replace(base, "")))
        page.goto(base + "#view=review&review=not-a-key", wait_until="networkidle")
        assert not any(url in requests for url in FIRST_READS), requests


def test_store_snapshot_metadata_does_not_scale_with_old_cards(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory)
    with _session(tmp_path, directory) as (_, base, _):
        for view in ("page", "poll"):
            request = urllib.request.Request(base + "comments.json?view=" + view, headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(request) as response:
                wire = response.read()
            body = gzip.decompress(wire)
            baseline = json.loads(body)
            for field in ("store_mark", "item_stamps", "omitted_stamps"):
                baseline.pop(field, None)
            plain = json.dumps(baseline, ensure_ascii=False, separators=(",", ":")).encode()
            baseline_wire = gzip.compress(plain, compresslevel=6, mtime=0)
            # A single fixed-size mark also has to fit this tiny projected fixture.
            assert len(body) - len(plain) <= max(64, len(plain) * 0.02)
            assert len(wire) - len(baseline_wire) <= max(64, len(baseline_wire) * 0.02)


def test_opening_earlier_feedback_keeps_new_questions_behind_refresh(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 2)
    with _session(tmp_path, directory) as (page, _base, _):
        rail = page.locator("#comment-list")
        new_question = rail.locator('[data-comment-id="new-question"]')
        old_question = rail.locator('[data-comment-id="old-0"]')
        assert old_question.count() == 0

        def add_question(route):
            # The read of the old cards comes after a question the last poll could not see.
            path = directory / "comments.json"
            store = json.loads(path.read_text())
            store["anchors"].setdefault("s:checks", []).append({
                "id": "new-question", "anchor_id": "s:checks", "version": "v1", "author": "agent:late",
                "status": "open", "text": "Did the new build pass?", "replies": [],
                "decision_request": {"prompt": "Did the new build pass?", "options": [{"id": "yes", "label": "Yes"}]},
            })
            path.write_text(json.dumps(store))
            route.continue_()

        page.route("**/comments.json?view=old*", add_question, times=1)
        rail.locator('[data-section-toggle="earlier"]').click()
        old_question.wait_for()
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # the next poll
        page.wait_for_timeout(700)
        assert new_question.count() == 0
        playwright.expect(page.locator("#aa-fresh .aa-fresh-n")).to_have_text("1")

        page.locator("#aa-fresh").click()
        new_question.wait_for()


def test_opening_earlier_feedback_holds_an_answer_edited_in_another_tab_for_refresh(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 2)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["s:old0"][0]["decision"].update(
        text="Original answer note", by="Browser Reviewer <reviewer@example.com>"
    )
    path.write_text(json.dumps(store))

    with _session(tmp_path, directory) as (page, base, _):
        old_selector = '#comment-list [data-comment-id="old-0"]'
        assert page.locator(old_selector).count() == 0
        other = page.context.new_page()
        other.set_default_timeout(8000)
        other.goto(base + "#view=review&feedback=old-0", wait_until="networkidle")
        old = other.locator(old_selector)
        edit = old.locator('[data-note-action="edit"][data-key="decision"]')
        note = old.locator('[data-note-edit][data-key="decision"]')
        edit.click()
        note.fill("Updated answer note")
        with other.expect_response(lambda r: "/api/comments/old-0/decision" in r.url) as saved:
            old.locator('[data-note-action="save"][data-key="decision"]').click()
        assert saved.value.ok
        playwright.expect(old).to_contain_text("Updated answer note")
        old.locator('[data-action="open-card"]').click()
        edit.click()
        note.fill("Unfinished answer edit")
        page.bring_to_front()

        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        playwright.expect(page.locator('#comment-list [data-comment-id="old-1"]')).to_be_visible()
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # the next poll
        playwright.expect(page.locator("#aa-fresh .aa-fresh-n")).to_have_text("1")
        playwright.expect(page.locator(old_selector)).to_have_count(0)
        page.locator("#aa-fresh").click()
        playwright.expect(page.locator(old_selector)).to_be_visible()

        # Opening a link to the answer still restores the draft from the other tab.
        page.goto(base + "#view=review&feedback=old-0")
        page.reload(wait_until="networkidle")
        linked = page.locator(old_selector + ".hl")
        playwright.expect(linked.locator('[data-note-edit][data-key="decision"]')).to_have_value("Unfinished answer edit")


def test_cold_link_restores_draft_when_its_omitted_answer_changed(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 2)
    with _session(tmp_path, directory) as (page, base, _):
        partial = page.request.get(base + "comments.json?view=page").json()
        assert all(c["id"] != "old-0" for items in partial["anchors"].values() for c in items)
        changed = page.request.post(base + "api/comments/old-0/decision", data={
            "verdict": "accept", "text": "Edited answer note",
        })
        assert changed.ok, changed.text()
        page.evaluate("""localStorage.setItem('annotate:drafts:' + location.pathname + ':review',
                         JSON.stringify({'note:old-0|decision': 'Unfinished answer edit'}))""")
        linked = page.context.new_page()
        linked.route("**/comments.json?view=page", lambda route: route.fulfill(json=partial), times=1)
        linked.goto(base + "#view=review&feedback=old-0", wait_until="networkidle")
        highlighted = linked.locator('#comment-list [data-comment-id="old-0"].hl')
        editor = highlighted.locator('[data-note-edit][data-key="decision"]')
        playwright.expect(editor).to_have_value("Unfinished answer edit")


def test_a_version_published_while_an_older_one_is_read_waits_for_refresh(tmp_path):
    directory = _directory(tmp_path)
    _long_history(directory, 2)
    _stage_review(tmp_path, directory, "v2")
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["d:q31"] = [_reissued_card("v2")]
    path.write_text(json.dumps(store))

    with _session(tmp_path, directory) as (first, base, restart):
        page = first.context.new_page()
        page.add_init_script(MANUAL_REVIEW_POLL)
        page.add_init_script("""localStorage.setItem('annotate:drafts:/:review',
            JSON.stringify({'say:old-0': 'Saved older draft'}));""")

        def publish_during_full_read(route):
            with page_storage.transaction(directory):
                activate(directory, "v2")
            restart()
            route.continue_()

        page.route("**/comments.json?view=old&list=version*", publish_during_full_read, times=1)
        with page.expect_response(lambda r: "view=old&list=version" in r.url) as loaded:
            page.goto(base + "#view=review&v=v0", wait_until="networkidle")
        assert "old-0" in loaded.value.json()["ids"]

        frame = page.locator("#content-frame")
        question = page.locator('#comment-list [data-comment-id="reissued-v2"]')
        playwright.expect(frame).to_have_attribute("data-version", "v0")  # the version in the address
        assert page.evaluate("window.AnnotateDocs.store().current_version") == "v1"
        assert page.evaluate("!!window.AnnotateDocs.findComment('old-0')")
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # the next poll
        playwright.expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")
        playwright.expect(question).to_have_count(0)
        page.locator("#aa-fresh").click()
        playwright.expect(frame).to_have_attribute("data-version", "v2")
        playwright.expect(question).to_be_visible()


def test_a_version_published_while_typed_texts_cards_are_read_waits_for_refresh(tmp_path):
    # #40118: the read that brings the cards of typed text by id shows only those cards, nothing of a newer version.
    directory = _directory(tmp_path)
    _long_history(directory, 2)
    _stage_review(tmp_path, directory, "v2")
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["anchors"]["d:q31"] = [_reissued_card("v2")]
    path.write_text(json.dumps(store))

    with _session(tmp_path, directory) as (first, base, restart):
        page = first.context.new_page()
        page.add_init_script(MANUAL_REVIEW_POLL)
        page.add_init_script("""localStorage.setItem('annotate:drafts:/:review',
            JSON.stringify({'say:old-0': 'Saved older draft'}));""")

        def publish_during_read(route):
            with page_storage.transaction(directory):
                activate(directory, "v2")
            restart()
            route.continue_()

        page.route("**/comments.json?view=page&also=*", publish_during_read, times=1)
        whole = []
        page.on("request", lambda r: whole.append(r.url) if "view=poll" in r.url else None)
        page.goto(base + "#view=review", wait_until="networkidle")
        frame = page.locator("#content-frame")
        question = page.locator('#comment-list [data-comment-id="reissued-v2"]')
        playwright.expect(page.locator('#comment-list [data-decision-say-ta="old-0"], #comment-list [data-reply-for="old-0"]').first).to_be_attached()
        playwright.expect(frame).to_have_attribute("data-version", "v1")
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # the next poll
        playwright.expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")
        playwright.expect(question).to_have_count(0)
        page.locator("#aa-fresh").click()
        playwright.expect(frame).to_have_attribute("data-version", "v2")
        playwright.expect(question).to_be_visible()
        assert not whole


def test_refresh_tapped_during_a_check_shows_the_version_the_button_names(tmp_path):
    # agent-annotate-gtuk: the read of an older card names v2 before the check has the versions; the tap waits for the check.
    directory = _directory(tmp_path)
    _long_history(directory, 2)
    _stage_review(tmp_path, directory, "v2")

    with _session(tmp_path, directory) as (first, base, restart):
        page = first.context.new_page()
        page.add_init_script(MANUAL_REVIEW_POLL)
        page.add_init_script("""localStorage.setItem('annotate:drafts:/:review',
            JSON.stringify({'say:old-0': 'Saved older draft'}));""")

        def publish_during_read(route):
            with page_storage.transaction(directory):
                activate(directory, "v2")
            restart()
            route.continue_()

        page.route("**/comments.json?view=page&also=*", publish_during_read, times=1)
        page.goto(base + "#view=review", wait_until="networkidle")
        frame = page.locator("#content-frame")
        playwright.expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")
        playwright.expect(frame).to_have_attribute("data-version", "v1")
        page.evaluate("""() => { const read = window.fetch, open = new Promise(done => { window.letGo = done; });
          window.fetch = async (url, options) => {
            if (String(url.url || url).includes('current.meta.json')) { window.held = true; await open; }
            return read(url, options);
          }; }""")
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")  # a check starts
        page.wait_for_function("() => window.held")
        page.locator("#aa-fresh").click()
        page.evaluate("() => window.letGo()")
        playwright.expect(frame).to_have_attribute("data-version", "v2")
        playwright.expect(page.locator("#aa-fresh .aa-fresh-v")).to_be_hidden()


def test_refresh_shows_the_question_that_took_the_place_of_a_withdrawn_one(tmp_path):
    """Both came since the last read, and one is withdrawn already: the button counts one, and Refresh shows one."""
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _):
        rail = page.locator("#comment-list")
        _agent(base, "api/comments/batch", {"items": [{
            "id": cid, "anchor_id": "s:checks", "version": "v1", "text": cid,
            "decision_request": {"prompt": cid, "options": [{"id": "yes", "label": "Yes"}]},
        } for cid in ("superseded-question", "replacement-question")]})
        _agent(base, "api/comments/superseded-question", {
            "decision_request": None, "withdraw_reason": "Superseded by a later question",
        }, method="PUT")
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        playwright.expect(page.locator("#aa-fresh .aa-fresh-n")).to_have_text("1")
        playwright.expect(rail.locator('[data-comment-id="replacement-question"]')).to_have_count(0)
        page.locator("#aa-fresh").click()
        playwright.expect(rail.locator('[data-comment-id="replacement-question"]')).to_be_visible()
        playwright.expect(rail.locator('[data-comment-id="superseded-question"]')).to_have_count(0)


def test_feedback_on_a_new_plan_revision_waits_for_refresh(tmp_path):
    directory = _directory(tmp_path)
    publish_plan_revision(directory, "rollout", "<h1>Rollout v1</h1>", title="Rollout")
    with _session(tmp_path, directory) as (page, base, _):
        page.goto(base + "#view=plans&plan=rollout", wait_until="networkidle")
        playwright.expect(page.frame_locator("#content-frame").get_by_role("heading", name="Rollout v1")).to_be_visible()
        publish_plan_revision(directory, "rollout", "<h1>Rollout v2</h1>", title="Rollout")
        _agent(base, "api/comments/batch", {"items": [{
            "id": f"plan-{version}", "anchor_id": "s:rollout", "doc": "plan:rollout", "version": version, "text": f"Is {version} right?",
            "decision_request": {"prompt": f"Is {version} right?", "options": [{"id": "yes", "label": "Yes"}]},
        } for version in ("v1", "v2")]})
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        cards = page.locator('#comment-list [data-comment-id="plan-v1"], #comment-list [data-comment-id="plan-v2"]')
        playwright.expect(page.locator("#aa-fresh .aa-fresh-n")).to_have_text("2")
        playwright.expect(cards).to_have_count(0)
        playwright.expect(page.frame_locator("#content-frame").get_by_role("heading", name="Rollout v1")).to_be_visible()
        page.locator("#aa-fresh").click()
        playwright.expect(cards).to_have_count(2)


def test_a_new_question_on_a_filed_plan_waits_for_refresh(tmp_path):
    directory = _directory(tmp_path)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    store["approved_plans"] = {"rollout": {
        "title": "Filed rollout", "current": "v1", "section": "approved", "managed": True,
        "history": [{"version": "v1", "source_version": "v1", "evidence_revision": "missing",
                     "label": "Approved", "source_card": "question-11", "by": "Reviewer",
                     "ts": "2026-10-01T00:00:00Z", "consequence": "Release."}],
    }}
    path.write_text(json.dumps(store))
    with _session(tmp_path, directory) as (page, base, _):
        page.goto(base + "#view=plans&plan=rollout", wait_until="networkidle")
        playwright.expect(page.frame_locator("#content-frame").get_by_role("heading", name="Filed rollout")).to_be_visible()
        _agent(base, "api/comments/batch", {"items": [{
            "id": "catalog-question", "anchor_id": "s:rollout", "doc": "plan:rollout", "version": "v1", "text": "Can we release?",
            "decision_request": {"prompt": "Can we release?", "options": [{"id": "yes", "label": "Yes"}]},
        }]})
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
        question = page.locator('#comment-list [data-comment-id="catalog-question"]')
        playwright.expect(page.locator("#aa-fresh .aa-fresh-n")).to_have_text("1")
        playwright.expect(question).to_have_count(0)
        page.locator("#aa-fresh").click()
        playwright.expect(question).to_be_visible()


def test_a_tab_open_during_a_restart_still_says_that_something_new_came(tmp_path):
    """Every release restarts the server, which then does not know what this tab has seen."""
    directory = _directory(tmp_path)
    _long_history(directory, 2)
    with _session(tmp_path, directory) as (page, base, restart):
        def ask(n):
            _agent(base, "api/comments/batch", {"items": [{
                "id": f"new-{n}", "anchor_id": "s:checks", "version": "v1", "text": "New?",
                "decision_request": {"prompt": f"New {n}?", "options": [{"id": "yes", "label": "Yes"}]},
            }]})
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")

        count = page.locator("#aa-fresh .aa-fresh-n")
        page.request.post(base + "api/comments/old-0/reply", data={"text": "From another computer"})  # an old card comes into the list
        restart()
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(700)
        before = count.text_content()
        ask(1)
        playwright.expect(count).to_have_text(str(int(before or 0) + 1))
        ask(2)
        playwright.expect(count).to_have_text(str(int(before or 0) + 2))
        assert page.locator('#comment-list [data-comment-id^="new-"]').count() == 0  # nothing moves under him
        page.locator("#aa-fresh").click()
        playwright.expect(page.locator('#comment-list [data-comment-id="new-2"]')).to_be_visible()
        playwright.expect(count).to_be_hidden()
        ask(3)
        playwright.expect(count).to_have_text("1")


def test_unchanged_multi_plan_full_store_revalidates_after_restart(tmp_path, monkeypatch):
    directory = _directory(tmp_path)
    for n in range(8):
        publish_plan_revision(directory, f"plan-{n}", f"<h1>Plan {n}</h1>", title=f"Plan {n}")
    monkeypatch.setenv("PYTHONHASHSEED", "1")
    with _session(tmp_path, directory) as (page, base, restart):
        _agent(base, "api/comments/batch", {"items": [{
            "id": f"note-{n}", "anchor_id": "s:checks", "doc": f"plan:plan-{n}",
            "version": "v1", "text": f"Agent note {n}",
        } for n in range(8)]})
        url = base + "comments.json?view=poll"
        etag = page.request.get(url).headers["etag"]
        monkeypatch.setenv("PYTHONHASHSEED", "2")
        restart()
        response = page.request.get(url, headers={"If-None-Match": etag})
        assert response.status == 304


def test_no_way_in_the_page_reads_the_whole_list(tmp_path):
    """#40128: 2.5 MB on a long page. Every way that once led to it, and every one that asks for cards at all."""
    directory = _directory(tmp_path)
    _long_history(directory, 120)
    path = directory / "comments.json"
    store = json.loads(path.read_text())
    card = next(c for cards in store["anchors"].values() for c in cards if c["id"] == "question-11")
    for n, (category, anchor) in enumerate((("library", "copy:item1"), ("findings", "s:finding"))):
        store["anchors"][anchor] = [{**card, "id": f"{category}-1", "number": 9001 + n, "category": category, "anchor_id": anchor}]
    path.write_text(json.dumps(store))
    publish_plan_revision(directory, "rollout", "<h1>Rollout v1</h1>", title="Rollout")
    publish_plan_revision(directory, "rollout", "<h1>Rollout v2</h1>", title="Rollout")
    with _session(tmp_path, directory) as (page, base, restart):
        page.set_default_timeout(15000)  # v0 has no document: the page waits 8 s for one before it follows the next press
        asked, tour = [], []

        def step(name):
            page.wait_for_load_state("networkidle")
            tour.append((name, sorted({parse_qs(urlsplit(u).query).get("view", ["none"])[0] for u in asked})))
            asked.clear()

        def poll():
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            page.wait_for_timeout(400)
        page.on("request", lambda r: asked.append(r.url) if urlsplit(r.url).path.endswith("/comments.json") else None)
        page.reload(wait_until="networkidle")
        step("load")
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        page.locator("#sec-body-earlier .citem").first.wait_for()
        step("Earlier feedback")
        page.locator("#earlier-search").fill("old")
        page.wait_for_timeout(700)
        step("its search")
        page.evaluate("() => AA.go({ view: 'review', v: 'v0' })")
        page.wait_for_function("() => document.querySelector('#content-frame').src.includes('v=v0')")
        page.wait_for_timeout(500)
        step("an older version")
        page.reload(wait_until="networkidle")
        step("load on it")
        page.goto(base + "#view=review&v=v1", wait_until="networkidle")
        page.reload(wait_until="networkidle")
        asked.clear()
        page.evaluate("() => { location.hash = 'view=review&c=old-0'; }")
        page.wait_for_function("() => !!AnnotateDocs.findComment('old-0')")
        step("a link to an old card")
        for view in ("library", "findings", "plans"):
            page.evaluate("view => AA.go({ view })", view)
            page.wait_for_function("view => AA.view === view", arg=view)
            page.wait_for_timeout(300)
            step(view)
            page.locator("#tab-history").click()
            if page.locator('[data-hist-filter="all"]').is_visible():
                page.locator('[data-hist-filter="all"]').click()
            page.wait_for_timeout(500)
            page.locator("#tab-feedback").click()
            step(view + ", History of all tabs")
        page.goto(base + "#view=plans&plan=rollout&v=v1", wait_until="networkidle")
        page.reload(wait_until="networkidle")
        step("an older plan")
        page.goto(base + "#view=review", wait_until="networkidle")
        page.reload(wait_until="networkidle")
        _loaded(page)
        page.route("**/comments.json*", lambda route: route.abort())
        poll()
        page.locator('#comment-list [data-section-toggle="earlier"]').click()
        poll()
        page.unroute("**/comments.json*")
        for _ in range(3):
            poll()
        step("after reads that failed")
        restart()
        for _ in range(3):
            poll()
        page.locator("#aa-fresh").click()
        page.wait_for_timeout(500)
        step("after a restart, and Refresh")
        page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
        page.wait_for_timeout(800)
        page.evaluate("() => AA.send.open()")
        rest = page.locator("[data-sum-rest]")
        if rest.count():
            rest.first.click()
            page.wait_for_timeout(500)
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        poll()
        step("a Send")
        assert not [t for t in tour if set(t[1]) - {"page", "old"}], tour
        read = dict(tour)  # each of these did ask for cards
        assert all(read[name] for name in ("load", "Earlier feedback", "its search", "an older version", "a link to an old card", "an older plan",
                                           "after reads that failed", "a Send")), tour
