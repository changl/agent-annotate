"""Late answer probe (Chang, #40100): an answer saved on the open vN page just after v(N+1) is published.

Records, per case, what the page shows before Refresh, after Refresh and after a full reload, then one Send.
Scratch: prints JSON lines (PROBE ...); it asserts nothing about the outcome.
"""

import http.server
import json
import socket
import threading
from contextlib import contextmanager, suppress

import pytest
from single_page import CHROME, feedback, ready
from test_explicit_send_browser import cli, delivery, hook
from test_send_small_fix import _card, _page, _publish, _rounds, _store, _words

from agent_annotate import sync_server

playwright = pytest.importorskip("playwright.sync_api")

N = 1  # the card every case answers (question-1, "Ship the alpha part?")
FOLLOW = "Follow-up note on the answered card"


@contextmanager
def late_page(tmp_path, monkeypatch, directory, width):
    """test_explicit_send_browser.sandbox_page, with the keychain flags and a width."""
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    bus = tmp_path / "bus" / "sandbox"
    target = {"handle": "sandbox-only", "pid": 123, "process_start": "sandbox", "agent": "codex"}
    record = {"slug_dir": str(directory), "bus_file": str(bus / "review.ndjson"), "owner_session": "sandbox-owner", "owner_target": target}
    monkeypatch.setattr(cli, "_registry_entries", lambda: [("sandbox", "review", record)])
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sandbox-owner")
    monkeypatch.setattr(cli, "BUS_OFFSET_ROOT", state / "bus-offsets")
    monkeypatch.setattr(hook, "STATE", str(state))
    monkeypatch.setattr(hook, "BUS_ROOT", str(bus.parent))
    monkeypatch.setattr(hook, "HOOK_OFFSET_ROOT", str(state / "hook-offsets"))
    monkeypatch.setattr(hook, "INBOX_OFFSET_ROOT", str(state / "bus-offsets"))
    (state / "sandbox.json").write_text(json.dumps({"project": "sandbox", "slugs": {"review": record}}))
    meta_path = directory / "current.meta.json"
    meta = json.loads(meta_path.read_text())
    meta["owner"] = {"owner_session": "sandbox-owner", "target": target}
    meta_path.write_text(json.dumps(meta))
    for module in (cli, delivery, sync_server):
        monkeypatch.setattr(module, "STATE_DIR", state)
    monkeypatch.setattr(cli, "LOCK_DIR", state / "locks")
    monkeypatch.setattr(delivery, "_target_ready", lambda target: (True, ""))
    monkeypatch.setattr(delivery, "_target_exited", lambda target: False)
    monkeypatch.setattr(delivery, "_orca", lambda *a: {"send": {"accepted": True, "prompt": {"stages": ["input_accepted"]}}})
    handler = sync_server.make_handler(artifact_dir=directory, public_base_path="", slug="review", bus_dir=bus,
                                       local_author="reviewer@example.com", skill_dir=sync_server.WEB_DIR)
    monkeypatch.setattr(handler, "_wake_feedback_owner", lambda self: delivery.dispatch_record(record, "sandbox", "review"))
    connections = set()
    accept = handler.setup
    monkeypatch.setattr(handler, "setup", lambda self: (accept(self), connections.add(self.connection))[0])
    for port in range(18700, 18800):
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
            break
        except OSError:
            continue
    else:
        pytest.fail("no sandbox port available in 18700-18799")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}/"
    try:
        with playwright.sync_playwright() as runner:
            browser = runner.chromium.launch(executable_path=str(CHROME), headless=True,
                                             args=["--use-mock-keychain", "--password-store=basic"])
            try:
                page = browser.new_page(viewport={"width": width, "height": 960})
                page.set_default_timeout(15000)
                page.goto(base, wait_until="networkidle")
                ready(page)
                yield page, base
            finally:
                browser.close()
    finally:
        httpd.shutdown()
        for connection in list(connections):
            with suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)
        httpd.server_close()
        thread.join(timeout=3)


SHOWN = """n => {
  const all = window.AnnotateDocs.comments(true).filter(c => c.number === n);
  const frame = document.getElementById('content-frame');
  return { frame: frame && frame.getAttribute('data-version'), send: (document.getElementById('send-count') || {}).textContent,
    fresh: (document.querySelector('#aa-fresh .aa-fresh-v') || {}).textContent || null,
    copies: all.map(c => { const el = document.querySelector('#comment-list [data-comment-id="' + c.id + '"]');
      return { id: c.id, v: c.version, withdrawn: !!c.withdrawn, status: c.status,
        decision: c.decision ? [c.decision.verdict, c.decision.text || null, !!c.decision.round_pending] : null,
        notes: (c.replies || []).filter(r => !String(r.author || '').startsWith('agent:')).map(r => [r.text, r.sent_at == null]),
        drawn: !!el, section: el ? ((el.closest('[data-section]') || {}).dataset || {}).section || null : null,
        text: el ? el.innerText.replace(/\\s+/g, ' ').slice(0, 160) : null }; }) };
}"""


def _look(page):
    feedback(page)
    page.wait_for_timeout(400)
    return page.evaluate(SHOWN, N)


def _send(page, width):
    if width == 390:
        page.evaluate("() => window.AnnotateDocs.setMobileSheetOpen(false)")
        page.locator("#round-finish-btn").click()
    else:
        page.locator("#send-btn").click()
    sub = page.locator("#round-confirm-sub").text_content()
    if page.locator("#round-submit-btn").is_disabled():
        return {"summary": sub, "pressed": False}
    page.locator("#round-submit-btn").click()
    page.wait_for_function("""() => !document.querySelector('#round-confirm-backdrop.vis')
        || /Failed|Not confirmed|Nothing new to send|Nothing was sent/.test(document.getElementById('round-confirm-sub').textContent)""",
                           timeout=40000)
    page.wait_for_timeout(1000)
    return {"summary": sub, "pressed": True,
            "after": page.evaluate("() => document.querySelector('#round-confirm-backdrop.vis') ? document.getElementById('round-confirm-sub').textContent : null")}


EXPECTED = {"choice": "Ship now", "choice-words": "Ship now\n\n" + _words(N), "words": _words(N), "follow-up": FOLLOW}


@pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])
@pytest.mark.parametrize("question", ["same", "changed", "withdrawn"])
@pytest.mark.parametrize("how", ["choice", "choice-words", "words", "follow-up"])
def test_probe(tmp_path, monkeypatch, width, question, how):
    directory = _page(tmp_path)
    with late_page(tmp_path, monkeypatch, directory, width) as (page, base):
        feedback(page)
        card = _card(page, N)
        if how == "follow-up":  # answered and sent on vN before the publication
            card.locator('[data-decision-action="custom"][data-option-id="now"]').click()
            page.wait_for_timeout(800)
            _send(page, width)
            feedback(page)
        changed = {N: lambda r: dict(r, prompt="Ship the alpha part, now with the new build?")} if question == "changed" else None
        numbers = [n for n in range(2, 15)] if question == "withdrawn" else None
        _publish(tmp_path, directory, base, "v2", changed=changed, numbers=numbers)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # a poll sees it; the page stays on v1
        page.wait_for_timeout(800)
        feedback(page)
        box = card.locator(f'[data-decision-say-ta="question-{N}"]')
        if how == "follow-up":
            if not box.count() and card.locator('[data-action="open-card"]').count():
                card.locator('[data-action="open-card"]').click()
            box.first.fill(FOLLOW)
            card.locator('[data-note-action="add"]').click()
        else:
            if how != "choice":
                box.fill(_words(N))
            if how == "words":
                card.locator('[data-note-action="add"]').click()
            else:
                card.locator('[data-decision-action="custom"][data-option-id="now"]').click()
        page.wait_for_timeout(1500)  # the save and its read
        out = {"before refresh": _look(page)}
        fresh = page.locator("#aa-fresh")
        if fresh.is_visible():
            fresh.click()
            page.wait_for_timeout(1500)
        out["after Refresh"] = _look(page)
        page.reload(wait_until="networkidle")
        ready(page)
        out["after reload"] = _look(page)
        before = len(_rounds(directory))
        out["send"] = _send(page, width)
        new = _rounds(directory)[before:]
        out["send"]["rounds"] = len(new)
        out["send"]["answers"] = [(a.get("comment_id"), a.get("text")) for r in new for a in r["answers"]]
        out["send"]["right words once"] = sum(EXPECTED[how] in (a.get("text") or "") for r in new for a in r["answers"]) == 1
        out["stored"] = [{"id": c["id"], "v": c["version"], "decision": (c.get("decision") or {}).get("text"),
                          "pending": (c.get("decision") or {}).get("round_pending", False), "withdrawn": bool(c.get("withdrawn")),
                          "notes": [(r["text"], r.get("sent_at") is None) for r in c.get("replies") or [] if not r["author"].startswith("agent:")]}
                         for c in _store(directory) if c.get("number") == N]
        print("PROBE", json.dumps({"case": [how, question, width], **out}, ensure_ascii=False))
