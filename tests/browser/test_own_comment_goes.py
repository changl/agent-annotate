"""The reviewer's own comment, edited after it went out, reaches the agent's inbox, together with a reply."""
from types import SimpleNamespace

import pytest
import test_send_window_rows as rows
from single_page import CHROME
from test_send_small_fix import _agent, _rounds, _store

from agent_annotate import cli

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not CHROME.exists(), reason="Google Chrome is not installed")
WIDTHS = pytest.mark.parametrize("width", [1440, 390], ids=["desk", "phone"])


class Comment:
    """His comment on the document, sent once and answered by the agent."""

    def __init__(self, base, directory, width, capsys):
        self.width, self.directory, self.capsys = width, directory, capsys
        rows._reviewer(base, "api/comments", {"anchor_id": "s:checks", "text": "First words", "version": "v1"})
        self.id = next(c for c in _store(directory) if c["text"] == "First words")["id"]
        rows._reviewer(base, "api/push-session", {})
        _agent(base, f"api/comments/{self.id}/reply", {"text": "The agent's answer"})
        self.inbox()
        self.at = f'#comment-list [data-comment-id="{self.id}"] '

    def inbox(self):
        """What the agent reads now."""
        self.capsys.readouterr()
        assert cli.cmd_inbox(SimpleNamespace(slug="review", project="sandbox", unread=True, json=False, verbose=False, all_events=False, category=None)) == 0
        return self.capsys.readouterr().out.partition(" comment ")[2].partition("\n14 cards")[0]

    def show(self, page):
        if self.width == 390:
            page.evaluate("() => AnnotateDocs.setMobileSheetOpen(true)")
        page.evaluate("() => document.querySelectorAll('#comment-list [data-section-toggle][aria-expanded=\"false\"]').forEach(b => b.click())")
        page.locator(self.at + '[data-action="menu"]').wait_for()

    def edit(self, page, text, saved=True):
        self.show(page)
        page.locator(self.at + '[data-action="menu"]').click()
        page.locator(self.at + '[data-action="edit"]').click()
        page.locator("#comment-list .edit-ta").fill(text)
        page.locator('#comment-list [data-action="edit-save"]').click()
        if saved:
            page.wait_for_function("([id, text]) => AnnotateDocs.findComment(id).text === text", arg=[self.id, text])

    def reply(self, page, text):
        self.show(page)
        page.locator(self.at + "[data-reply-for]").fill(text)
        page.locator(self.at + '[data-action="reply"]').click()
        page.wait_for_function("([id, text]) => AnnotateDocs.findComment(id).replies.some(r => r.text === text && !r.pending)", arg=[self.id, text])

    def send(self, page):
        rows._open(page, self.width)
        row = page.locator(f'#sum-list [data-sum-id="{self.id}"] .rl-note').inner_text()
        page.locator("#round-submit-btn").click()
        page.wait_for_function("() => !AA.send.isOpen()", timeout=30000)
        last = _rounds(self.directory)[-1]
        (answer,), (line,) = last["answers"], last["receipt"]
        return row, answer["text"], line["answer"], self.inbox()


@WIDTHS
@pytest.mark.parametrize("did, said", [(["edit"], "Edited comment: New words"), (["reply"], "A reply"),
                                       (["edit", "reply"], "Edited comment: New words\n\nA reply")], ids=["edit", "reply", "both"])
def test_the_window_the_receipt_and_the_inbox_say_the_same(tmp_path, monkeypatch, capsys, width, did, said):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        page = computer()
        for what in did:
            comment.edit(page, "New words") if what == "edit" else comment.reply(page, "A reply")
        rows._shows(page, "1")
        assert comment.send(page) == (said,) * 4
        rows._shows(page, "0")


@WIDTHS
def test_an_edit_on_one_computer_goes_with_the_send_of_another(tmp_path, monkeypatch, capsys, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        one, other = computer(), computer()
        comment.edit(one, "New words")
        comment.reply(one, "A reply")
        rows._polls(other)
        rows._shows(other, "1")
        assert comment.send(other) == ("Edited comment: New words\n\nA reply",) * 4
        comment.edit(one, "Newest words")  # after that Send, before this computer has heard of it
        rows._polls(one)
        rows._shows(one, "1")
        assert comment.send(one) == ("Edited comment: Newest words",) * 4


@WIDTHS
def test_a_send_waits_for_an_edit_on_its_way(tmp_path, monkeypatch, capsys, width):
    with rows._computers(tmp_path, monkeypatch, width) as (computer, directory, base, _sends):
        comment = Comment(base, directory, width, capsys)
        page = computer()
        comment.reply(page, "A reply")
        waiting = []
        page.route(f"**/api/comments/{comment.id}*", lambda route: waiting.append(route) if route.request.method == "PUT" else route.continue_())
        comment.edit(page, "New words", saved=False)
        rows._open(page, width)
        page.locator("#round-submit-btn").click()
        page.wait_for_timeout(1500)
        assert len(waiting) == 1 and len(_rounds(directory)) == 1  # the one that sent the comment first
        waiting[0].continue_()
        page.wait_for_function("() => !AA.send.isOpen()", timeout=30000)
        assert comment.inbox() == "Edited comment: New words\n\nA reply"
        assert [line["answer"] for line in _rounds(directory)[-1]["receipt"]] == ["Edited comment: New words\n\nA reply"]
