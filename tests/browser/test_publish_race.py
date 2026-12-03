"""A publication that lands mid-Send or mid-Refresh never splits the page across versions (agent-annotate-d41).

A Send is filed under the Review version the reviewer was shown: the document the frame last rendered.
"""

import json
import os
import re
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import sandbox_page, wait_sends
from test_send_after_update import cards
from test_workspace_intent import _page

import agent_annotate
from agent_annotate.pagegen import generate
from agent_annotate.review_versions import fingerprint, read_draft
from agent_annotate.store import write_json

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")


def rounds(directory):
    path = directory / "rounds.ndjson"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def pending_answer(directory):
    store = json.loads((directory / "comments.json").read_text())
    return (store["anchors"]["d:q11"][0].get("decision") or {}).get("round_pending")


def publish(tmp_path, directory, base, n):
    """Publish v<n> of the test page, its body marked so the frame shows which version it holds."""
    v = f"v{n}"
    text = (tmp_path / "review.md").read_text().replace("version: v1", f"version: {v}")
    source = tmp_path / f"{v}.md"
    source.write_text(text.replace("Build passed on both machines.", f"Build passed on both machines. Body marker {v}."))
    generate(source, directory)
    draft = read_draft(directory, v)
    draft.update(verified=True, fingerprint=fingerprint(directory, v))
    write_json(directory / f".review-drafts/{v}.json", draft)
    new_cards = json.loads((directory / f"versions/{v}.cards.json").read_text())
    body = {"items": [dict(c, version=v) for c in new_cards], "idempotency": "anchor",
            "publish_version": {"version": v, "preview": draft["preview"]}}
    request = Request(base + "api/comments/batch", data=json.dumps(body).encode(),
                      headers={"X-Annotate-Agent": "agent:review-test", "Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        assert response.status == 200


def pick(page):
    feedback(page)
    page.locator('#comment-list [data-comment-id="question-11"] .decision-btn').first.click()
    page.wait_for_function("() => window.AnnotateDocs.comments().find(c => c.id === 'question-11')"
                           "?.decision?.round_pending && !document.querySelector('[data-comment-id=question-11] .is-pending-save')")


def show_send(page):
    page.locator("#send-btn").click()
    expect(page.locator("#round-confirm-backdrop")).to_be_visible()


def body_text(page):
    return page.frame_locator("#content-frame").locator("body").inner_text()


def test_a_send_racing_a_publish_is_filed_once_under_the_version_shown(tmp_path, monkeypatch):
    # The Send's own check is answered for v1, then v2 is published before that answer arrives.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        pick(page)
        show_send(page)
        held = []

        def preflight(route):
            if held:
                return route.continue_()
            held.append(route.request.url)
            response = route.fetch()
            publish(tmp_path, directory, base, 2)
            route.fulfill(response=response)

        page.route("**/comments.json?view=*", preflight)
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        assert held and [r["version"] for r in rounds(directory)] == ["v1"]
        assert not pending_answer(directory) and len(sends) == 1
        assert "Body marker" not in body_text(page)


def test_refresh_with_a_metadata_read_held_open_shows_one_version(tmp_path, monkeypatch):
    # A poll's current.meta.json read is held while v2 is published and its store read arrives.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, _sends):
        base = page.url.split("#")[0]
        held = []
        page.route("**/current.meta.json*", lambda route: held.append(route))
        publish(tmp_path, directory, base, 2)
        with page.expect_response(lambda r: "comments.json?view=" in r.url):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        assert held, "the poll made no metadata read to hold"
        page.locator("#aa-fresh").click()
        try:
            page.wait_for_function("() => document.querySelector('#content-frame').dataset.version === 'v2'", timeout=3000)
        except playwright.TimeoutError:
            pass  # reported below with what is on screen
        shown = page.evaluate("""() => ({frame: document.querySelector('#content-frame').dataset.version,
            banner: document.querySelector('#aa-fresh .aa-fresh-v').textContent,
            cards: [...document.querySelectorAll('#comment-list [data-comment-id]')].map(el => el.dataset.commentId)
              .map(id => window.AnnotateDocs.comments().find(c => c.id === id)?.version)})""")
        for route in held:
            route.continue_()
        page.unroute("**/current.meta.json*")
        # On 2.40.4: {'frame': 'v1', 'banner': 'v2', 'cards': ['v2']}, v2's question in the v1 document.
        assert shown["frame"] == "v2" and shown["cards"] and set(shown["cards"]) == {"v2"}, shown


def test_a_notes_only_send_is_filed_under_the_version_shown(tmp_path, monkeypatch):
    # PR 234 review, blocker 1: v2 is published while the push of a loose note on v1 is on its way.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        feedback(page)
        assert page.evaluate("""() => fetch('./api/comments', {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({anchor_id: 's:checks', anchor_label: 'Checks', version: 'v1', text: 'Loose note on v1'})}).then(r => r.ok)""")
        page.locator("#aa-fresh").click()
        expect(page.locator("#send-count")).to_have_text("1")
        show_send(page)
        page.route("**/api/push-session", lambda route: (publish(tmp_path, directory, base, 2), route.continue_()))
        page.locator("#round-submit-btn").click()
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        # 2.40.4 and 72f0b3b filed it under v2, which the reviewer had not seen.
        assert [(r["version"], [a["text"] for a in r["answers"]]) for r in rounds(directory)] == [("v1", ["Loose note on v1"])]


def test_send_waits_for_the_refreshed_document_and_files_under_it(tmp_path, monkeypatch):
    # PR 234 review 2, blocker 1: Refresh to v2 while the v2 document is held. The rail already shows v2's
    # new question; d7d21c3 let it be answered and sent under v1, and put the receipt under v2.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        base = page.url.split("#")[0]
        source = tmp_path / "review.md"
        source.write_text(source.read_text().replace("When should we release?", "What is the v2-only release time?"))
        publish(tmp_path, directory, base, 2)
        held = []
        page.route("**/content?v=v2", lambda route: held.append(route))
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")
        page.locator("#aa-fresh").click()
        expect(page.locator("#content-frame")).to_have_attribute("data-version", "v2")
        assert held and "Body marker v2" not in body_text(page)
        feedback(page)
        cid = next(c["id"] for c in cards(directory) if c["version"] == "v2" and c.get("decision_request"))
        question = page.locator(f'#comment-list [data-comment-id="{cid}"]')
        expect(question).to_contain_text("What is the v2-only release time?")
        question.locator(".decision-btn").first.click()
        page.wait_for_function("(id) => AnnotateDocs.comments().find(c => c.id === id)?.decision?.round_pending", arg=cid)
        show_send(page)
        expect(page.locator("#round-submit-btn")).to_be_disabled()
        held[0].continue_()
        expect(page.frame_locator("#content-frame").locator("body")).to_contain_text("Body marker v2")
        expect(page.locator("#round-submit-btn")).to_be_enabled()
        page.route("**/api/history*", lambda route: route.abort())  # keep the receipt made at Send
        with page.expect_response(lambda r: r.request.method == "POST" and "api/rounds/submit" in r.url) as reply:
            page.locator("#round-submit-btn").click()
        assert reply.value.status == 200 and reply.value.request.post_data_json["version"] == "v2"
        page.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        [sent] = rounds(directory)
        assert sent["version"] == "v2" and cid in [a["comment_id"] for a in sent["answers"]]
        # The receipt History shows at once is filed under the same version as the request.
        assert page.evaluate("() => AA.send.receipts().filter(r => r.fresh).map(r => r.version)") == ["v2"]


def test_two_tabs_sending_one_shared_draft_send_it_once(tmp_path, monkeypatch):
    # PR 234 review, blocker 4: two tabs of one browser hold the same General feedback draft and both Send.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (fixture, directory, _, sends):
        base = fixture.url.split("#")[0]
        context = fixture.context.browser.new_context(viewport={"width": 1440, "height": 1000})
        a, b = context.new_page(), context.new_page()
        for tab in (a, b):
            tab.set_default_timeout(5000)
            tab.goto(base, wait_until="networkidle")
            ready(tab)
        pick(a)
        b.bring_to_front()
        b.locator("#aa-fresh").click()
        expect(b.locator("#send-count")).to_have_text("1")
        a.bring_to_front()
        show_send(a)
        note = "Only one copy of this browser-shared draft should be sent."
        a.locator("#sum-gf-ta").fill(note)
        a.locator("#sum-gf-ta").press("Control+Enter")
        b.bring_to_front()
        b.reload(wait_until="networkidle")
        ready(b)
        show_send(b)
        expect(b.locator("#sum-gf-ta")).to_have_value(note)
        creates, rounds_held = [], []
        for tab in (a, b):
            tab.route(re.compile(r"/api/comments(?:\?|$)"), lambda route: creates.append(route), times=1)
            tab.route("**/api/rounds/submit*", lambda route: rounds_held.append(route), times=1)
        a.locator("#round-submit-btn").click()
        b.locator("#round-submit-btn").click()
        until = time.monotonic() + 5
        while len(creates) != 2 and time.monotonic() < until:
            b.wait_for_timeout(20)
        assert len(creates) == 2 and all(r.request.post_data_json["text"] == note for r in creates)
        for route in creates:
            route.continue_()
        until = time.monotonic() + 5
        while len(rounds_held) != 2 and time.monotonic() < until:
            b.wait_for_timeout(20)
        assert len(rounds_held) == 2
        publish(tmp_path, directory, base, 2)
        for route in rounds_held:
            route.continue_()
        for tab in (a, b):
            tab.bring_to_front()
            tab.locator("#round-confirm-backdrop").wait_for(state="hidden")
        wait_sends(sends, 1)
        b.wait_for_timeout(500)
        assert len([c for c in cards(directory) if c["text"] == note]) == 1
        assert sum([a["text"] for a in r["answers"]].count(note) for r in rounds(directory)) == 1
        assert [r["version"] for r in rounds(directory)] == ["v1"] and len(sends) == 1


# Blocker 3 needs a server that can be killed mid-Send: a child process running the code under test.
CHILD = r"""
import http.server, signal, sys
from pathlib import Path
from agent_annotate import review_history, sync_server
directory, bus, marker, port = sys.argv[1:]
handler = sync_server.make_handler(artifact_dir=Path(directory), public_base_path='', slug='review',
    bus_dir=Path(bus), local_author='reviewer@example.com', skill_dir=sync_server.WEB_DIR)
handler._wake_feedback_owner = lambda self: None
if marker != '-':
    def hold(directory, event):  # the outbox is on disk; History is not yet written
        Path(marker).touch()
        signal.pause()
    review_history.save_round = hold
with http.server.ThreadingHTTPServer(('127.0.0.1', int(port)), handler) as server:
    server.serve_forever()
"""


def child_port():
    for port in range(18799, 18779, -1):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    pytest.fail("no sandbox port available in 18780-18799")


@contextmanager
def child_server(directory, bus, port, marker=None):
    env = os.environ | {"PYTHONPATH": str(Path(agent_annotate.__file__).parents[1])}
    process = subprocess.Popen([sys.executable, "-c", CHILD, str(directory), str(bus), str(marker or "-"), str(port)],
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    base = f"http://127.0.0.1:{port}/"
    try:
        until = time.monotonic() + 10
        while True:
            try:
                with urlopen(base, timeout=1):
                    break
            except OSError:
                if process.poll() is not None:
                    pytest.fail(process.stderr.read())
                assert time.monotonic() < until
                time.sleep(.05)
        yield process, base
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)
        process.stderr.close()


@pytest.mark.parametrize("refresh_first", [False, True])
def test_a_retry_after_a_crash_and_a_publish_is_one_delivery(tmp_path, monkeypatch, refresh_first):
    # PR 234 review, blocker 3: the server dies after the Send reached the outbox and before History;
    # the retry meets a publication of v2. On 72f0b3b the retry was refused (409), and after Refresh
    # the same answer went out again under a second delivery ID.
    # Review 2, blocker 2 (refresh_first): the reviewer follows Refresh to v2 before retrying; on d7d21c3
    # the version made the same answer a new delivery, filed under v2, and the owner got it twice.
    from agent_annotate import cli, delivery
    directory = _page(tmp_path)
    marker, bus = tmp_path / "outbox-on-disk", tmp_path / "bus" / "sandbox"
    target = {"handle": "sandbox-only", "pid": 123, "process_start": "sandbox", "agent": "codex"}
    meta = json.loads((directory / "current.meta.json").read_text())
    meta["owner"] = {"owner_session": "sandbox-owner", "target": target}
    (directory / "current.meta.json").write_text(json.dumps(meta))
    def events():
        return [json.loads(line) for line in (bus / "review.ndjson").read_text().splitlines()]

    port = child_port()
    with playwright.sync_playwright() as runner:
        browser = runner.chromium.launch(executable_path=str(CHROME), headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.set_default_timeout(5000)
            with child_server(directory, bus, port, marker) as (process, base):
                page.goto(base, wait_until="networkidle")
                ready(page)
                pick(page)
                show_send(page)
                page.locator("#round-submit-btn").click()
                until = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < until:
                    time.sleep(.02)
                assert marker.exists()
                process.kill()
                process.wait(timeout=5)
            expect(page.locator("#round-confirm-sub")).to_contain_text("Failed to submit")
            assert rounds(directory) == [] and pending_answer(directory)
            with child_server(directory, bus, port):
                if refresh_first:
                    publish(tmp_path, directory, base, 2)
                    page.locator("#round-cancel-btn").click()
                    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                    expect(page.locator("#aa-fresh .aa-fresh-v")).to_have_text("v2")
                    page.locator("#aa-fresh").click()
                    expect(page.frame_locator("#content-frame").locator("body")).to_contain_text("Body marker v2")
                    show_send(page)
                else:
                    page.route("**/api/rounds/submit*",
                               lambda route: (publish(tmp_path, directory, base, 2), route.continue_()), times=1)
                with page.expect_response(lambda r: r.request.method == "POST" and "api/rounds/submit" in r.url) as reply:
                    page.locator("#round-submit-btn").click()
                assert reply.value.status == 200
                page.locator("#round-confirm-backdrop").wait_for(state="hidden")
            pushes = [e for e in events() if e["event"] == "session_push"]
            assert len({e["delivery_id"] for e in pushes}) == 1, pushes
            assert {e["version"] for e in events() if e["event"] == "round_submitted"} == {"v1"}
            assert [r["version"] for r in rounds(directory)] == ["v1"] and not pending_answer(directory)
            calls = []
            monkeypatch.setattr(delivery, "_target_ready", lambda _: (True, ""))
            monkeypatch.setattr(delivery, "_target_exited", lambda _: False)

            def fake_orca(*args):
                calls.append(args)
                return {"send": {"accepted": True, "prompt": {"stages": ["input_accepted"]}}}

            monkeypatch.setattr(delivery, "_orca", fake_orca)
            for module in (cli, delivery):  # this run's own delivery journal: each case uses project "sandbox"
                monkeypatch.setattr(module, "STATE_DIR", tmp_path / "state")
            record = {"slug_dir": str(directory), "bus_file": str(bus / "review.ndjson"), "owner_session": "sandbox-owner",
                      "owner_target": target, "url": base}
            cli.STATE_DIR.mkdir(exist_ok=True, parents=True)
            (cli.STATE_DIR / "sandbox.json").write_text(json.dumps({"project": "sandbox", "slugs": {"review": record}}))
            delivery.dispatch_record(record, "sandbox", "review")
            assert len(calls) == 1
        finally:
            browser.close()


def add_note(page, text, **extra):
    response = page.request.post(page.url.split("#")[0] + "api/comments", headers={"Sec-Fetch-Site": "same-origin"},
                                 data={"anchor_id": "s:checks", "anchor_label": "Checks", "version": "v1", "text": text, **extra})
    assert response.ok, response.text()
    return response.json()


def two_tabs(page):
    context = page.context.browser.new_context(viewport={"width": 1440, "height": 1000})
    tabs = context.new_page(), context.new_page()
    for tab in tabs:
        tab.set_default_timeout(5000)
        tab.goto(page.url.split("#")[0], wait_until="networkidle")
        ready(tab)
    return tabs


def wait_held(page, routes, count):
    until = time.monotonic() + 7
    while len(routes) < count and time.monotonic() < until:
        page.wait_for_timeout(20)
    assert len(routes) == count


def test_independent_comments_with_the_same_text_stay_distinct(tmp_path, monkeypatch):
    # Review 2, blocker 3: d7d21c3 returned the first comment for a second, independent create of the
    # same text at the same anchor, and for the same text on another Plan that shares the section ID.
    from agent_annotate.categories import publish_plan_revision
    directory = _page(tmp_path)
    for plan in ("launch", "second"):
        publish_plan_revision(directory, plan, '<section data-anchor-id="s:checks">Checks</section>', title=plan)
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"], directory=directory) as (page, _, _, sends):
        first, again = add_note(page, "Check the totals."), add_note(page, "Check the totals.")
        a = add_note(page, "Check the totals.", category="plans", doc="plan:launch")
        b = add_note(page, "Check the totals.", category="plans", doc="plan:second")
        assert len({first["id"], again["id"], a["id"], b["id"]}) == 4 and b["doc"] == "plan:second"
        # One draft posted twice is one comment.
        draft = add_note(page, "From one draft", draft_id="draft-0001-abcdef")
        assert add_note(page, "From one draft", draft_id="draft-0001-abcdef")["id"] == draft["id"]
        reply = page.request.post(page.url.split("#")[0] + "api/push-session", data={"version": "v1"})
        assert reply.json()["flagged_count"] == 5
        wait_sends(sends, 1)
        texts = [x["text"] for x in rounds(directory)[0]["answers"]]
        assert texts.count("Check the totals.") == 4 and texts.count("From one draft") == 1


def test_a_shared_draft_whose_second_create_arrives_late_is_sent_once(tmp_path, monkeypatch):
    # Review 2, blocker 3: two tabs hold one General feedback draft; the second tab's create is held until
    # the first tab's Send was delivered. d7d21c3 stored it twice and the owner got it twice.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        a, b = two_tabs(page)
        a.bring_to_front()
        pick(a)
        show_send(a)
        note = "One browser draft, two tabs"
        a.locator("#sum-gf-ta").fill(note)
        a.locator("#sum-gf-ta").press("Control+Enter")
        b.bring_to_front()
        b.reload(wait_until="networkidle")
        ready(b)
        show_send(b)
        expect(b.locator("#sum-gf-ta")).to_have_value(note)
        creates = []
        for tab in (a, b):
            tab.route(re.compile(r"/api/comments(?:\?|$)"), lambda route: creates.append(route), times=1)
        a.locator("#round-submit-btn").click()
        wait_held(a, creates, 1)
        b.locator("#round-submit-btn").click()
        wait_held(b, creates, 2)
        creates[0].continue_()
        expect(a.locator("#round-confirm-backdrop")).to_be_hidden()
        wait_sends(sends, 1)
        creates[1].continue_()
        expect(b.locator("#round-confirm-backdrop")).to_be_hidden()
        b.wait_for_timeout(500)
        assert len([c for c in cards(directory) if c["text"] == note]) == 1
        assert sum(x["text"] == note for r in rounds(directory) for x in r["answers"]) == 1
        assert len(rounds(directory)) == 1 and len(sends) == 1


def test_a_shared_reply_draft_is_sent_once(tmp_path, monkeypatch):
    # Review 2, blocker 4: a reply typed in one tab is restored in a second; both Send. d7d21c3 saved the
    # reply twice and delivered both copies.
    with sandbox_page(tmp_path, monkeypatch, ["input_accepted"]) as (page, directory, _, sends):
        request = Request(page.url.split("#")[0] + "api/comments", data=json.dumps({
            "anchor_id": "s:checks", "anchor_label": "Checks", "version": "v1", "text": "Agent feedback prompt"}).encode(),
            headers={"X-Annotate-Agent": "agent:review-test", "Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            cid = json.load(response)["id"]
        a, b = two_tabs(page)
        note = "One browser reply shared by both tabs."
        box = f'#comment-list [data-reply-for="{cid}"]'
        a.bring_to_front()
        feedback(a)
        a.locator(box).fill(note)
        a.wait_for_function("(text) => Object.values(localStorage).some(v => v.includes(text))", arg=note)
        b.bring_to_front()
        b.reload(wait_until="networkidle")
        ready(b)
        feedback(b)
        expect(b.locator(box)).to_have_value(note)
        show_send(a)
        show_send(b)
        replies, pushes = [], []
        for tab in (a, b):
            tab.route(f"**/api/comments/{cid}/reply*", lambda route: replies.append(route), times=1)
            tab.route("**/api/push-session", lambda route: pushes.append(route), times=1)
        a.locator("#round-submit-btn").click()
        b.locator("#round-submit-btn").click()
        wait_held(b, replies, 2)
        for route in replies:
            route.continue_()
        wait_held(b, pushes, 2)
        for route in pushes:
            route.continue_()
        for tab in (a, b):
            expect(tab.locator("#round-confirm-backdrop")).to_be_hidden()
        wait_sends(sends, 1)
        b.wait_for_timeout(500)
        [card] = [c for c in cards(directory) if c["id"] == cid]
        assert [r["text"] for r in card["replies"]].count(note) == 1
        [sent] = rounds(directory)
        assert sent["answers"][0]["text"].count(note) == 1 and len(sends) == 1
