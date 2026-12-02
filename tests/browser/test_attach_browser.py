"""Round 18: Attach in every card's words box and in General feedback, kept on the server until it is sent."""

import json

import pytest
from test_keep_drafts import _directory, _loaded, _session

playwright = pytest.importorskip("playwright.sync_api")

from single_page import CHROME  # noqa: E402

pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(64))
FILES = [{"name": "screen.png", "mimeType": "image/png", "buffer": PNG},
         {"name": "spec.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4\n%r18\n"},
         {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"three things to fix"}]
RAIL = '#comment-list [data-att="say:question-11"]'


def _attach_json(directory):
    try:
        return json.loads((directory / "attach.json").read_text())
    except OSError:
        return {}


def test_files_go_with_the_answer_from_any_device_and_leave_its_draft_when_sent(tmp_path):
    directory = _directory(tmp_path)
    with _session(tmp_path, directory) as (page, base, _restart):
        frame = page.frame_locator("#content-frame")
        page.locator('#comment-list [data-attbox="say:question-11"] [data-attin]').set_input_files(FILES)
        page.wait_for_function("s => document.querySelectorAll(s + ' .fc:not(.up)').length === 3", arg=RAIL)
        assert page.locator(RAIL + " img.ic").count() == 1  # the picture as a thumbnail, the rest by type
        # The card drawn in the document shows the same files.
        assert frame.locator('[data-att="say:question-11"] .fc').count() == 3
        # A file the agent can't take is refused with the reason, and nothing is uploaded.
        page.locator('#comment-list [data-attbox="say:question-11"] [data-attin]').set_input_files(
            [{"name": "tool.exe", "mimeType": "application/octet-stream", "buffer": b"MZ"}])
        assert "isn't a file the agent can take" in page.locator('#comment-list [data-attno="say:question-11"]').text_content()
        assert len(_attach_json(directory)["drafts"]["say:question-11"]) == 3

        # Another device (a fresh browser, no local drafts) sees the files on the unsent answer.
        other = page.context.browser.new_context(viewport={"width": 1440, "height": 960}).new_page()
        other.set_default_timeout(8000)
        other.goto(base + "#view=review")
        _loaded(other)
        other.wait_for_function("s => document.querySelectorAll(s + ' .fc').length === 3", arg=RAIL)
        other.context.close()

        # × takes one off, on the server too.
        page.locator(RAIL + ' .fc:has-text("notes.txt") [data-attx]').click()
        page.wait_for_function("s => document.querySelectorAll(s + ' .fc').length === 2", arg=RAIL)
        names = lambda: sorted(f["name"] for f in _attach_json(directory)["drafts"]["say:question-11"])  # noqa: E731
        for _ in range(30):
            if len(names()) == 2:
                break
            page.wait_for_timeout(100)
        assert names() == ["screen.png", "spec.pdf"]  # uploads run side by side, in any order
        removed = [p for p in (directory / "attachments").iterdir() if p.name.endswith("-notes.txt")]
        assert removed == []  # its bytes went with it

        # Answering lists each file (path on this Mac) under the words; the draft starts empty again.
        frame.locator('textarea[data-strip-say="question-11"]').fill("Use these two.")
        frame.locator('[data-strip-item="question-11"] .annotate-decision-btns button').first.click()
        for _ in range(50):
            decision = json.loads((directory / "comments.json").read_text())["anchors"]["d:q11"][0].get("decision") or {}
            if "2 files:" in (decision.get("text") or ""):
                break
            page.wait_for_timeout(100)
        text = decision["text"]
        assert "Use these two." in text and "2 files:" in text
        for _ in range(50):
            sent = _attach_json(directory)
            if len(sent.get("sent") or {}) == 2:
                break
            page.wait_for_timeout(100)
        assert len(sent["sent"]) == 2 and not sent["drafts"].get("say:question-11")
        for rel in sent["sent"]:
            assert f"{directory.resolve()}/{rel}" in text and (directory / rel).exists()
        page.wait_for_function("s => !document.querySelector(s + ' .fc')", arg=RAIL)

        # General feedback takes files the same way.
        page.locator("#general-feedback-toggle").click()
        page.locator("#gf [data-attin]").set_input_files(FILES[1:2])
        page.wait_for_function("() => document.querySelectorAll('#gf .att .fc:not(.up)').length === 1")
        assert page.locator("#gf [data-attbox]").get_attribute("data-attbox") == "gf:review"
        assert [f["name"] for f in _attach_json(directory)["drafts"]["gf:review"]] == ["spec.pdf"]
